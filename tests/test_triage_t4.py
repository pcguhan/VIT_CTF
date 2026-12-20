from datetime import datetime, timedelta
import tarfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from docker.errors import NotFound

from tests.ui_fixture import app, seed
from models import db
from models.challenge import Challenge
from models.container import ContainerInstance
from models.settings import DockerSettings
from models.submission import Solve
from services.container_manager import container_orchestrator
from services.container_reconciliation import reconcile_containers


class ContainerTriage(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()
        self.headers = {'X-CSRF-Token': 'triage-t4-token'}
        self.enterContext(patch.dict(app.config, CHALLENGE_BIND_ADDRESS='127.0.0.1'))
        self.enterContext(patch.dict('os.environ', FLAG_HMAC_SECRET='triage-t4-secret'))
        self.docker = self.enterContext(patch.object(container_orchestrator, 'docker_client', Mock()))
        self.enterContext(patch.object(container_orchestrator, '_ensure_docker_client'))
        self.docker.images.get.return_value = SimpleNamespace(
            attrs={'Config': {'ExposedPorts': {'8000/tcp': {}}}}
        )
        self.docker.containers.run.side_effect = self.run_docker_container
        self.docker.containers.get.side_effect = self.get_docker_container
        self.docker.containers.list.side_effect = lambda **_: list(self.running.values())
        self.running = {}

        with app.app_context():
            first = db.session.get(Challenge, 1)
            first.docker_enabled = True
            first.docker_image = 'triage/challenge:latest'
            second = Challenge(
                name='Second container challenge', description='Test challenge', category='Web',
                flag='VIT{fixture}', docker_enabled=True, docker_image=first.docker_image,
            )
            db.session.add(second)
            db.session.add(DockerSettings(port_range_start=30000, port_range_end=30001))
            db.session.commit()
            self.second_challenge_id = second.id
        self.login()

    def run_docker_container(self, image, **options):
        container_id = f'container-{self.docker.containers.run.call_count}'
        container = Mock(id=container_id, short_id=container_id, status='running')
        container.name = options['name']
        container.remove.side_effect = lambda **_: self.running.pop(container_id)
        self.running[container_id] = container
        return container

    def get_docker_container(self, container_id):
        if container_id not in self.running:
            raise NotFound('Container has been removed')
        return self.running[container_id]

    def login(self, *, admin=False):
        with self.client.session_transaction() as session:
            session['_user_id'] = '1:fixture-admin' if admin else '2:fixture-player'
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True
            session['_csrf_token'] = self.headers['X-CSRF-Token']

    def action(self, action, challenge_id=1, **kwargs):
        return self.client.post(
            f'/container/{action}', headers=self.headers, json={'challenge_id': challenge_id}, **kwargs,
        )

    def status(self, challenge_id=1):
        response = self.client.get('/container/status', query_string={'challenge_id': challenge_id})
        self.assertEqual(response.status_code, 200, response.json)
        self.assertTrue(response.json['success'])
        return response.json

    def start(self, **kwargs):
        response = self.action('start', **kwargs)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(response.json['status'], 'running')
        return response.json['container']

    def submit(self, flag):
        return self.client.post('/labs/1/submit', headers=self.headers, data={'flag': flag})

    def set_docker_settings(self, **values):
        with app.app_context():
            settings = DockerSettings.get_config()
            for key, value in values.items():
                setattr(settings, key, value)
            db.session.commit()

    def test_player_and_admin_manage_their_own_instances(self):
        player_instance = self.start()
        self.assertEqual(player_instance['user_id'], 2)
        self.login(admin=True)
        self.assertEqual(self.status()['status'], 'none')
        admin_instance = self.start()
        self.assertEqual(admin_instance['user_id'], 1)
        self.assertEqual(self.status()['container']['id'], admin_instance['id'])

        for admin, instance in ((True, admin_instance), (False, player_instance)):
            with self.subTest(admin=admin):
                self.login(admin=admin)
                docker_container = self.get_docker_container(instance['container_id'])
                self.assertEqual(self.status()['container']['id'], instance['id'])
                stopped = self.action('stop')
                self.assertEqual(stopped.status_code, 200, stopped.json)
                self.assertEqual(self.status()['status'], 'none')
                docker_container.stop.assert_called_once_with(timeout=10)
                docker_container.remove.assert_called_once_with()

    def test_restart_replaces_container_and_enforces_cooldown(self):
        original = self.start()
        original_docker = self.get_docker_container(original['container_id'])
        first_restart = self.action('revert')
        self.assertEqual(first_restart.status_code, 200, first_restart.json)
        replacement = first_restart.json['container']
        self.assertNotEqual(replacement['container_id'], original['container_id'])
        original_docker.remove.assert_called_once_with(force=True)

        second_restart = self.action('revert')
        self.assertEqual(second_restart.status_code, 400, second_restart.json)
        self.assertEqual(second_restart.json['status'], 'cooldown')
        remaining = second_restart.json['remaining_seconds']
        self.assertGreater(remaining, 0)
        self.assertLessEqual(remaining, 300)
        self.assertEqual(second_restart.json['error'], f'Please wait {remaining} seconds before reverting')
        self.assertEqual(self.status()['container']['id'], replacement['id'])
        self.assertEqual(self.docker.containers.run.call_count, 2)
        self.get_docker_container(replacement['container_id']).remove.assert_not_called()

        with app.app_context():
            old_instance = db.session.get(ContainerInstance, original['id'])
            new_instance = db.session.get(ContainerInstance, replacement['id'])
            self.assertEqual(old_instance.status, 'stopped')
            self.assertIsNotNone(new_instance.last_revert_time)
            self.assertEqual(new_instance.last_revert_time, old_instance.last_revert_time)
            after_cooldown = new_instance.last_revert_time + timedelta(minutes=5, seconds=1)

        with patch('services.container_manager.datetime', wraps=datetime) as clock:
            clock.utcnow.return_value = after_cooldown
            later_restart = self.action('revert')
        self.assertEqual(later_restart.status_code, 200, later_restart.json)
        self.assertNotEqual(later_restart.json['container']['id'], replacement['id'])

    def test_expiry_reconciliation_stops_instance_and_frees_slot(self):
        instance = self.start()
        docker_container = self.get_docker_container(instance['container_id'])
        with app.app_context():
            stored = db.session.get(ContainerInstance, instance['id'])
            stored.expires_at = datetime.utcnow() - timedelta(seconds=1)
            db.session.commit()

        reconcile_containers(app)

        docker_container.stop.assert_called_once_with(timeout=10)
        docker_container.remove.assert_called_once_with(force=True)
        self.assertEqual(self.status()['status'], 'none')
        with app.app_context():
            self.assertEqual(db.session.get(ContainerInstance, instance['id']).status, 'stopped')
        self.assertNotEqual(self.start()['container_id'], instance['container_id'])

    def test_player_solve_stops_container_even_during_revert_cooldown(self):
        self.start()
        restarted = self.action('revert')
        self.assertEqual(restarted.status_code, 200, restarted.json)
        active = restarted.json['container']
        docker_container = self.get_docker_container(active['container_id'])
        flag = self.docker.containers.run.call_args.kwargs['environment']['FLAG']

        solved = self.submit(flag)

        self.assertEqual(solved.status_code, 200, solved.json)
        self.assertTrue(solved.json['success'])
        self.assertEqual(self.status()['status'], 'none')
        docker_container.stop.assert_called_once_with(timeout=10)
        docker_container.remove.assert_called_once_with()
        with app.app_context():
            self.assertEqual(Solve.query.one().user_id, 2)

    def test_player_solve_respects_disabled_auto_stop(self):
        self.set_docker_settings(auto_cleanup_on_solve=False)
        active = self.start()
        flag = self.docker.containers.run.call_args.kwargs['environment']['FLAG']

        solved = self.submit(flag)

        self.assertEqual(solved.status_code, 200, solved.json)
        self.assertTrue(solved.json['success'])
        self.assertEqual(self.status()['container']['id'], active['id'])
        self.get_docker_container(active['container_id']).stop.assert_not_called()
        with app.app_context():
            self.assertEqual(Solve.query.one().user_id, 2)

    def test_admin_flag_test_keeps_container_running_without_a_solve(self):
        self.login(admin=True)
        active = self.start()
        flag = self.docker.containers.run.call_args.kwargs['environment']['FLAG']

        tested = self.submit(flag)

        self.assertEqual(tested.status_code, 200, tested.json)
        self.assertTrue(tested.json['test'])
        self.assertEqual(self.status()['container']['id'], active['id'])
        self.get_docker_container(active['container_id']).stop.assert_not_called()
        with app.app_context():
            self.assertEqual(Solve.query.count(), 0)

    def test_per_user_limit_refuses_second_challenge(self):
        self.start()
        denied = self.action('start', self.second_challenge_id)
        self.assertEqual(denied.status_code, 400, denied.json)
        self.assertEqual(denied.json['error'], 'You already have 1 active instance. Stop one first.')
        self.assertEqual(denied.json['existing_challenge_id'], 1)
        self.docker.containers.run.assert_called_once()

    def test_global_limit_applies_across_player_and_admin(self):
        self.set_docker_settings(max_concurrent_containers=1)
        self.start()
        self.login(admin=True)
        denied = self.action('start', self.second_challenge_id)
        self.assertEqual(denied.status_code, 400, denied.json)
        self.assertIn('server has reached its challenge instance limit', denied.json['error'])
        self.docker.containers.run.assert_called_once()

    def test_exhausted_ports_report_the_problem_and_retry_can_use_last_free_port(self):
        self.set_docker_settings(port_range_end=30000)
        self.assertEqual(self.start()['host_port'], 30000)
        self.login(admin=True)
        denied = self.action('start', self.second_challenge_id)
        self.assertEqual(denied.status_code, 400, denied.json)
        self.assertIn('No available ports in range', denied.json['error'])
        self.assertEqual(self.status(self.second_challenge_id)['status'], 'none')
        self.docker.containers.run.assert_called_once()

        self.set_docker_settings(port_range_end=30001)
        self.assertEqual(self.start(challenge_id=self.second_challenge_id)['host_port'], 30001)

    def test_reconciliation_marks_externally_killed_or_removed_containers_stopped(self):
        for removed in (False, True):
            with self.subTest(removed=removed):
                instance = self.start()
                docker_container = self.get_docker_container(instance['container_id'])
                if removed:
                    self.running.pop(docker_container.id)
                else:
                    docker_container.status = 'exited'

                reconcile_containers(app)

                self.assertEqual(self.status()['status'], 'none')
                with app.app_context():
                    self.assertEqual(db.session.get(ContainerInstance, instance['id']).status, 'stopped')
                docker_container.stop.assert_not_called()

    @patch.dict(app.config, SERVER_NAME='arena.example.test:8080')
    def test_docker_publishes_on_bind_address_and_connection_uses_reachable_host(self):
        self.login()
        instance = self.start()
        port = instance['host_port']
        self.assertEqual(instance['connection_info'], f'http://arena.example.test:{port}')
        self.assertEqual(self.status()['container']['connection_info'], instance['connection_info'])
        self.assertEqual(self.docker.containers.run.call_args.kwargs['ports'], {'8000/tcp': ('127.0.0.1', port)})

        self.login(admin=True)
        self.set_docker_settings(hostname='tcp://docker.example.test:2376')
        with app.app_context():
            db.session.get(Challenge, 1).docker_connection_info = 'nc {host} {port}'
            db.session.commit()
        instance = self.start()
        self.assertEqual(instance['connection_info'], f"nc docker.example.test {instance['host_port']}")
        self.assertEqual(self.status()['container']['connection_info'], instance['connection_info'])

    def test_flag_environment_value_is_accepted_without_a_flag_file(self):
        instance = self.start()
        flag = self.docker.containers.run.call_args.kwargs['environment']['FLAG']
        self.assertRegex(flag, r'^VIT\{[0-9a-f]{64}\}$')
        self.get_docker_container(instance['container_id']).put_archive.assert_not_called()
        response = self.submit(flag)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertTrue(response.json['success'])

    def test_configured_flag_file_contains_the_same_valid_flag_as_the_environment(self):
        with app.app_context():
            db.session.get(Challenge, 1).docker_flag_path = '/challenge/data/flag.txt'
            db.session.commit()
        instance = self.start()
        docker_container = self.get_docker_container(instance['container_id'])
        docker_container.put_archive.assert_called_once()
        root, stream = docker_container.put_archive.call_args.args
        self.assertEqual(root, '/')
        with tarfile.open(fileobj=stream, mode='r') as archive:
            self.assertEqual(archive.getnames(), ['challenge/data/flag.txt'])
            flag = archive.extractfile('challenge/data/flag.txt').read().decode('utf-8')
        self.assertEqual(flag, self.docker.containers.run.call_args.kwargs['environment']['FLAG'])
        response = self.submit(flag)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertTrue(response.json['success'])
