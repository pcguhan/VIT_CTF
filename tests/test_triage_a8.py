import re
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from docker.errors import ImageNotFound, NotFound

from tests.ui_fixture import app, seed
from models import db
from models.challenge import Challenge
from models.container import ContainerInstance
from models.settings import DockerSettings
from services.cache import cache_service
from services.container_manager import container_orchestrator


class ContainerLimits(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()
        self.enterContext(patch.dict(app.config, {'CHALLENGE_BIND_ADDRESS': '127.0.0.1'}))
        self.docker = self.enterContext(patch.object(container_orchestrator, 'docker_client', MagicMock()))
        self.enterContext(patch.object(container_orchestrator, '_ensure_docker_client', return_value=None))
        self.docker.images.get.return_value = SimpleNamespace(
            attrs={'Config': {'ExposedPorts': {'8000/tcp': {}}}}
        )
        self.container = MagicMock(id='container-1', short_id='short-1')
        self.container.name = 'challenge-instance'
        self.docker.containers.run.return_value = self.container
        self.docker.containers.get.side_effect = NotFound('Container not found')

        self.image = 'a8-test/challenge:latest'
        with app.app_context():
            first = db.session.get(Challenge, 1)
            first.docker_enabled = True
            first.docker_image = self.image
            second = Challenge(
                name='Second Docker challenge', description='Test challenge', category='Web',
                flag='VIT{example}', docker_enabled=True, docker_image=self.image,
            )
            db.session.add(second)
            db.session.add(DockerSettings(
                allowed_repositories='a8-test/', max_containers_per_user=1,
                max_concurrent_containers=10, max_memory_mb=768, max_cpu_percent=37.5,
                port_range_start=30000, port_range_end=30000,
            ))
            db.session.commit()
            self.second_challenge_id = second.id
        self.login()

    def token(self, path='/login'):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        return re.search(r'name="csrf-token" content="([^"]+)"', response.text).group(1)

    def login(self, admin=False):
        with self.client.session_transaction() as session:
            session['_user_id'] = '1:fixture-admin' if admin else '2:fixture-player'
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True

    def post_instance(self, action='start', challenge_id=1):
        return self.client.post(
            f'/container/{action}', json={'challenge_id': challenge_id},
            headers={'X-CSRF-Token': self.token(f'/labs/{challenge_id}')},
        )

    def test_docker_receives_resource_limits(self):
        response = self.post_instance()
        self.assertEqual(response.status_code, 200, response.json)
        self.docker.containers.run.assert_called_once()
        options = self.docker.containers.run.call_args.kwargs
        self.assertEqual(options['mem_limit'], '768m')
        self.assertEqual(options['nano_cpus'], 375_000_000)
        self.assertEqual(options['pids_limit'], 256)
        self.assertEqual(options['ports'], {'8000/tcp': ('127.0.0.1', 30000)})

    def test_resource_limits_are_omitted_when_unset_or_nonpositive(self):
        for memory, cpu in ((None, None), (0, -1)):
            with self.subTest(memory=memory, cpu=cpu), app.app_context():
                settings = DockerSettings.get_config()
                settings.max_memory_mb = memory
                settings.max_cpu_percent = cpu
                db.session.commit()
                self.assertEqual(self.post_instance().status_code, 200)
                options = self.docker.containers.run.call_args.kwargs
                self.assertNotIn('mem_limit', options)
                self.assertNotIn('nano_cpus', options)
                self.assertEqual(options['pids_limit'], 256)
                db.session.delete(ContainerInstance.query.one())
                db.session.commit()

    def test_per_user_limit_counts_running_and_starting_instances(self):
        self.assertEqual(self.post_instance().status_code, 200)
        for status in ('running', 'starting'):
            with self.subTest(status=status):
                with app.app_context():
                    ContainerInstance.query.one().status = status
                    db.session.commit()
                response = self.post_instance(challenge_id=self.second_challenge_id)
                self.assertEqual(response.status_code, 400, response.json)
                self.assertEqual(response.json['error'], 'You already have 1 active instance. Stop one first.')
                self.assertEqual(response.json['existing_challenge_id'], 1)
        self.docker.containers.run.assert_called_once()

    def test_global_limit_counts_running_and_starting_instances_across_users(self):
        with app.app_context():
            DockerSettings.get_config().max_concurrent_containers = 1
            db.session.commit()
        self.assertEqual(self.post_instance().status_code, 200)
        self.login(admin=True)
        for status in ('running', 'starting'):
            with self.subTest(status=status):
                with app.app_context():
                    ContainerInstance.query.one().status = status
                    db.session.commit()
                response = self.post_instance(challenge_id=self.second_challenge_id)
                self.assertEqual(response.status_code, 400, response.json)
                self.assertIn('server has reached its challenge instance limit', response.json['error'])
        self.docker.containers.run.assert_called_once()

    def test_run_failure_removes_partial_container_and_releases_reservation(self):
        self.docker.containers.run.side_effect = RuntimeError('Docker failed to start the container')
        self.docker.containers.get.side_effect = None
        self.docker.containers.get.return_value = self.container
        with self.assertLogs(app.logger, level='ERROR'):
            response = self.post_instance()
        self.assertEqual(response.status_code, 400, response.json)
        with app.app_context():
            failed = ContainerInstance.query.one()
            self.assertEqual(failed.status, 'error')
            self.docker.containers.get.assert_called_once_with(failed.container_name)
        self.container.remove.assert_called_once_with(force=True)

        self.docker.containers.run.side_effect = None
        response = self.post_instance(challenge_id=self.second_challenge_id)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(response.json['container']['host_port'], 30000)

    def test_exception_before_docker_run_marks_reservation_as_error(self):
        with patch.object(container_orchestrator, '_log_event', side_effect=[RuntimeError('Failed to log'), None]):
            with self.assertLogs(app.logger, level='ERROR'):
                response = self.post_instance()
        self.assertEqual(response.status_code, 400, response.json)
        self.docker.containers.run.assert_not_called()
        with app.app_context():
            self.assertEqual(ContainerInstance.query.one().status, 'error')

    def test_failure_after_docker_run_removes_container_and_cached_session(self):
        with patch.object(container_orchestrator, '_build_connection_info', side_effect=RuntimeError):
            with self.assertLogs(app.logger, level='ERROR'):
                response = self.post_instance()
        self.assertEqual(response.status_code, 400, response.json)
        self.container.remove.assert_called_once_with(force=True)
        with app.app_context():
            instance = ContainerInstance.query.one()
            self.assertEqual(instance.status, 'error')
            self.assertIsNone(cache_service.get(f'container_session:{instance.session_id}'))

    def test_image_pull_retries_with_the_same_reservation(self):
        self.docker.containers.run.side_effect = [ImageNotFound('Image missing'), self.container]
        response = self.post_instance()
        self.assertEqual(response.status_code, 200, response.json)
        self.docker.images.pull.assert_called_once_with(self.image)
        first, retry = self.docker.containers.run.call_args_list
        self.assertEqual(first, retry)
        with app.app_context():
            self.assertEqual(ContainerInstance.query.one().status, 'running')

    def test_failed_revert_removal_leaves_current_instance_running(self):
        self.assertEqual(self.post_instance().status_code, 200)
        self.docker.containers.get.side_effect = None
        self.docker.containers.get.return_value = self.container
        self.container.remove.side_effect = RuntimeError('Docker could not remove the container')
        with self.assertLogs(app.logger, level='ERROR'):
            response = self.post_instance('revert')
        self.assertEqual(response.status_code, 400, response.json)
        self.docker.containers.run.assert_called_once()
        with app.app_context():
            self.assertEqual(ContainerInstance.query.one().status, 'running')

    def test_revert_uses_the_global_admission_limit(self):
        self.assertEqual(self.post_instance().status_code, 200)
        with app.app_context():
            DockerSettings.get_config().max_concurrent_containers = 0
            db.session.commit()
        response = self.post_instance('revert')
        self.assertEqual(response.status_code, 400, response.json)
        self.assertIn('server has reached its challenge instance limit', response.json['error'])
        self.docker.containers.run.assert_called_once()
        with app.app_context():
            self.assertEqual(ContainerInstance.query.one().status, 'stopped')
