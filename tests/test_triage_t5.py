import csv
import gzip
import json
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from tests.ui_fixture import app, seed
from models import db
from models.branching import ChallengeFlag
from models.challenge import Challenge
from models.container import ContainerInstance
from models.file import ChallengeFile
from models.hint import Hint, HintUnlock
from models.notification import Notification
from models.notification_read import NotificationRead
from models.settings import DockerSettings, Settings
from models.submission import Solve
from models.user import User
from services.cache import cache_service
from services.container_manager import container_orchestrator
from services.file_storage import file_storage
from services.websocket import socketio
from utils.flag_hmac import generate_hmac_flag



def _png():
    from io import BytesIO
    from PIL import Image
    out = BytesIO()
    Image.new('RGB', (8, 8), (10, 20, 30)).save(out, 'PNG')
    return out.getvalue()

class AdminFunctionsTriage(unittest.TestCase):
    challenge_form = {
        'name': 'Triage challenge',
        'category': 'Local',
        'description': 'A local fixture.',
        'difficulty': 'easy',
        'flag': 'VIT{triage}',
        'is_visible': 'true',
    }

    def setUp(self):
        seed()
        self.client = self.login('1:fixture-admin')
        self.player = self.login('2:fixture-player')
        self.headers = self.csrf_headers(self.client)

    @staticmethod
    def login(identity):
        client = app.test_client()
        with client.session_transaction() as session:
            session['_user_id'] = identity
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True
        return client

    def csrf_headers(self, client):
        response = client.get('/api/session')
        self.assertEqual(response.status_code, 200)
        return {'X-CSRF-Token': response.json['csrf_token']}

    def mutate(self, path, *, method='POST', status=200, invalidates=None, **kwargs):
        with ExitStack() as stack:
            spies = []
            for name, args in (invalidates or {}).items():
                owner = Settings if name == 'clear_cache' else cache_service
                spy = stack.enter_context(patch.object(owner, name, wraps=getattr(owner, name)))
                spies.append((name, spy, [call(*item) for item in args]))
            response = self.client.open(path, method=method, headers=self.headers, **kwargs)
            self.assertEqual(response.status_code, status, response.text[:250])
            if response.is_json:
                self.assertTrue(response.json.get('success'), response.json)
            for name, spy, expected in spies:
                self.assertEqual(spy.call_args_list, expected, name)
            return response

    def edit(self, challenge_id=1, **fields):
        return self.mutate(
            f'/admin/challenges/{challenge_id}/edit', status=302,
            data={**self.challenge_form, **fields},
            invalidates={
                'invalidate_challenge': [(challenge_id,)], 'invalidate_all_challenges': [()],
                'invalidate_stats': [()], 'invalidate_scoreboard': [()],
            },
        )

    def setting_form(self, path, data, expected, *, keys=None, scoreboard=False):
        invalidates = {'clear_cache': [(key,) for key in (keys or expected)]}
        if scoreboard:
            invalidates['invalidate_scoreboard'] = [()]
        self.mutate(path, status=302, data=data, invalidates=invalidates)
        with app.app_context():
            for key, value in expected.items():
                self.assertIsNotNone(Settings.query.filter_by(key=key).one_or_none())
                self.assertEqual(Settings.get(key), value, key)

    def test_create_edit_and_delete_challenge_refresh_platform_stats(self):
        prior = self.client.get('/scoreboard/api/stats').json
        self.mutate('/admin/challenges/create', status=302, data=self.challenge_form,
                    invalidates={'invalidate_all_challenges': [()], 'invalidate_stats': [()]})
        with app.app_context():
            challenge = Challenge.query.filter_by(name=self.challenge_form['name']).one()
            challenge_id = challenge.id
            self.assertEqual(challenge.flag, self.challenge_form['flag'])
        created = self.client.get('/scoreboard/api/stats').json
        self.assertEqual(created['total_challenges'], prior['total_challenges'] + 1)
        self.assertEqual(created['challenges_by_category']['Local'], 1)

        self.edit(challenge_id, name='Edited challenge', category='Web', initial_points='250')
        with app.app_context():
            challenge = db.session.get(Challenge, challenge_id)
            self.assertEqual((challenge.name, challenge.category, challenge.initial_points),
                             ('Edited challenge', 'Web', 250))
        self.assertEqual(self.client.get('/scoreboard/api/stats').json['challenges_by_category'],
                         {'Web': 2})

        with TemporaryDirectory(dir='.') as folder, patch.object(file_storage, 'upload_folder', folder):
            self.mutate(f'/admin/challenges/{challenge_id}/delete', invalidates={
                'invalidate_challenge': [(challenge_id,)], 'invalidate_all_challenges': [()],
                'invalidate_scoreboard': [()], 'invalidate_stats': [()],
            })
        with app.app_context():
            self.assertIsNone(db.session.get(Challenge, challenge_id))
        self.assertEqual(self.client.get('/scoreboard/api/stats').json, prior)

    def test_web_and_local_support_both_delivery_modes(self):
        with TemporaryDirectory() as folder, patch.object(file_storage, 'upload_folder', folder), \
                patch.dict(app.config, UPLOAD_FOLDER=folder):
            for category in Challenge.CATEGORIES:
                for docker in (False, True):
                    with self.subTest(category=category, docker=docker):
                        name = f'{category}-{docker}'
                        form = dict(self.challenge_form, name=name, category=category.lower(),
                                    docker_enabled=str(docker).lower(), docker_image='fixture:latest')
                        if category == 'Local':
                            form['files'] = (BytesIO(b'ISO download fixture'), 'event.ISO')
                        self.mutate('/admin/challenges/create', status=302, data=form)
                        catalog = self.player.get('/challenges/api/catalog').json['challenges']
                        item = next(row for row in catalog if row['name'] == name)
                        self.assertEqual((item['category'], item['docker_enabled']), (category, docker))
                        detail = self.player.get(f"/challenges/{item['id']}/api").json
                        if category == 'Local':
                            with self.player.get(detail['files'][0]['download_url']) as result:
                                self.assertEqual(result.data, b'ISO download fixture')
                        self.edit(item['id'], category=category, docker_enabled=str(not docker).lower(),
                                  docker_image='fixture:latest')
                        with app.app_context():
                            saved = db.session.get(Challenge, item['id'])
                            self.assertEqual((saved.category, saved.docker_enabled), (category, not docker))

    def test_invalid_category_leaves_existing_challenge_untouched(self):
        for url in ('/admin/challenges/create', '/admin/challenges/1/edit'):
            result = self.client.post(url, headers=self.headers, data=dict(self.challenge_form, category='Other'))
            self.assertIn('Choose Web or Local', result.text)
        with app.app_context():
            self.assertEqual(Challenge.query.count(), 1)
            self.assertEqual(db.session.get(Challenge, 1).name, 'Inspect the request')

    def test_legacy_category_conversion_is_repeatable(self):
        from scripts.db_schema import normalize_challenge_categories

        cases = [
            ('web', False, 'vm.ISO', 'Local'), ('web', False, 'vm.ova', 'Local'),
            ('web', False, None, 'Web'), ('Forensics', True, None, 'Web'),
            ('Misc', False, None, 'Local'), ('LOCAL', True, None, 'Local'),
            ('Web', False, 'vm.iso', 'Web'), ('Local', True, None, 'Local'),
        ]
        with app.app_context():
            ids = []
            for label, docker, filename, _ in cases:
                row = Challenge(name='Legacy', category=label, description='', flag='fixture', docker_enabled=docker)
                db.session.add(row)
                db.session.flush()
                ids.append(row.id)
                if filename:
                    db.session.add(ChallengeFile(challenge_id=row.id, original_filename=filename,
                                                 stored_filename=filename, filepath=filename, relative_path=filename))
            db.session.commit()
            for _ in range(2):
                with db.engine.begin() as conn:
                    normalize_challenge_categories(conn)
                db.session.expire_all()
                for row_id, (_, docker, _, expected) in zip(ids, cases):
                    row = db.session.get(Challenge, row_id)
                    self.assertEqual((row.category, row.docker_enabled), (expected, docker))

    def test_upload_and_delete_files_and_images(self):
        with TemporaryDirectory(dir='.') as folder:
            with patch.dict(app.config, UPLOAD_FOLDER=folder), patch.object(file_storage, 'upload_folder', folder):
                self.edit(files=(BytesIO(b'attachment'), 'triage.txt'),
                          images=(BytesIO(b'png fixture'), 'triage.png'))
                for kind, filename, contents in (
                    ('files', 'triage.txt', b'attachment'), ('images', 'triage.png', b'png fixture'),
                ):
                    with self.subTest(kind=kind), app.app_context():
                        record = ChallengeFile.query.filter_by(original_filename=filename).one()
                        self.assertEqual((record.challenge_id, record.is_image), (1, kind == 'images'))
                        file_id, filepath, url = record.id, Path(record.filepath), record.get_download_url()
                    with self.subTest(kind=kind):
                        with self.player.get(url) as download:
                            self.assertEqual((download.status_code, download.data), (200, contents))
                        self.mutate(f'/admin/challenges/{kind}/{file_id}/delete',
                                    invalidates={'invalidate_challenge': [(1,)]})
                        with app.app_context():
                            self.assertIsNone(db.session.get(ChallengeFile, file_id))
                            stored_urls = getattr(db.session.get(Challenge, 1), kind)
                            self.assertEqual(json.loads(stored_urls), [])
                        self.assertFalse(filepath.exists())
                        self.assertEqual(self.player.get(url).status_code, 404)

    def test_add_and_delete_additional_flag_preserves_solve(self):
        self.edit(**{'additional_flags[]': 'VIT{bonus}', 'flag_labels[]': 'Bonus'})
        with app.app_context():
            flag = ChallengeFlag.query.filter_by(flag_label='Bonus').one()
            self.assertEqual((flag.challenge_id, flag.flag_value), (1, 'VIT{bonus}'))
            flag_id = flag.id
            solve = Solve(user_id=2, challenge_id=1, flag_id=flag_id, points_earned=100)
            db.session.add(solve)
            db.session.commit()
            solve_id = solve.id
        self.mutate(f'/admin/challenges/flags/{flag_id}/delete', invalidates={
            'invalidate_challenge': [(1,)], 'invalidate_all_challenges': [()],
        })
        with app.app_context():
            self.assertIsNone(db.session.get(ChallengeFlag, flag_id))
            solve = db.session.get(Solve, solve_id)
            self.assertEqual((solve.flag_id, solve.points_earned), (None, 100))

    def test_add_edit_reorder_and_delete_hint(self):
        self.edit(**{'hint_content[]': 'Look again', 'hint_cost[]': '15', 'hint_order[]': '1'})
        with app.app_context():
            hint = Hint.query.filter_by(content='Look again').one()
            self.assertEqual((hint.challenge_id, hint.cost, hint.order), (1, 15, 1))
            hint_id = hint.id
        self.edit(**{
            'existing_hint_content_1': 'Inspect the response headers.',
            'existing_hint_order_1': '1',
            f'existing_hint_content_{hint_id}': 'Inspect the body.',
            f'existing_hint_cost_{hint_id}': '20',
            f'existing_hint_order_{hint_id}': '0',
        })
        with app.app_context():
            hints = Hint.query.filter_by(challenge_id=1).order_by(Hint.order).all()
            self.assertEqual([(hint.id, hint.order) for hint in hints], [(hint_id, 0), (1, 1)])
            self.assertEqual((hints[0].content, hints[0].cost), ('Inspect the body.', 20))
            db.session.add(HintUnlock(hint_id=hint_id, user_id=2, cost_paid=20))
            db.session.commit()
        self.client.get('/scoreboard/api/data')
        self.mutate(f'/admin/hints/{hint_id}/delete', invalidates={
            'invalidate_challenge': [(1,)], 'invalidate_scoreboard': [()], 'invalidate_user': [(2,)],
        })
        with app.app_context():
            self.assertIsNone(db.session.get(Hint, hint_id))
            self.assertIsNone(HintUnlock.query.filter_by(hint_id=hint_id).first())
        self.assertEqual(self.client.get('/scoreboard/api/data').json[0]['score'], 0)

    def test_branching_admin_routes_are_gone(self):
        for path in ('/admin/branching', '/admin/branching/flags', '/admin/branching/prerequisites'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_toggle_challenge_enabled(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                self.assertEqual(self.client.get('/scoreboard/api/stats').json['total_challenges'],
                                 int(not enabled))
                self.mutate('/admin/challenges/1/toggle-enabled', invalidates={
                    'invalidate_challenge': [(1,)], 'invalidate_all_challenges': [()],
                    'invalidate_stats': [()],
                })
                with app.app_context():
                    self.assertIs(db.session.get(Challenge, 1).is_enabled, enabled)
                self.assertEqual(self.client.get('/scoreboard/api/stats').json['total_challenges'],
                                 int(enabled))

    def test_admin_toggle_is_refused_and_active_changes_refresh_standings(self):
        response = self.client.post('/admin/users/2/toggle-admin', headers=self.headers)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json, {'success': False, 'message': 'Admin access is configured in the environment.'})
        with app.app_context():
            self.assertFalse(db.session.get(User, 2).is_admin)
        for path, field, value, expected_ids in (
            ('toggle-active', 'is_active', False, []),
            ('toggle-active', 'is_active', True, [2]),
        ):
            with self.subTest(path=path, value=value):
                self.client.get('/scoreboard/api/data')
                self.mutate(f'/admin/users/2/{path}', invalidates={'invalidate_scoreboard': [()]})
                with app.app_context():
                    self.assertIs(getattr(db.session.get(User, 2), field), value)
                self.assertEqual([row['id'] for row in self.client.get('/scoreboard/api/data').json],
                                 expected_ids)

    def test_user_points_adjustment_persists_in_export(self):
        self.mutate('/admin/users/2/adjust-points', json={'points': 35, 'reason': 'Triage adjustment'},
                    invalidates={'invalidate_scoreboard': [()], 'invalidate_user': [(2,)]})
        with app.app_context():
            adjustment = Solve.query.one()
            self.assertEqual((adjustment.user_id, adjustment.challenge_id, adjustment.points_earned),
                             (2, None, 35))
        response = self.client.get('/admin/users/export')
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment', response.headers['Content-Disposition'])
        rows = {row['ID']: row for row in csv.DictReader(StringIO(response.text))}
        self.assertEqual((rows['1']['Role'], rows['1']['Score']), ('Admin', ''))
        self.assertEqual((rows['2']['Role'], rows['2']['Score']), ('Participant', '35'))

    def player_socket(self):
        live = socketio.test_client(app, namespace='/live', flask_test_client=self.player)
        self.addCleanup(live.disconnect, namespace='/live')
        server = socketio.server
        # Route JSON broadcasts through the test client's packet queue.
        def queue_packet(sid, outgoing):
            server._send_packet(sid, server.packet_class(encoded_packet=outgoing.data))

        transport = patch.object(server, '_send_eio_packet', side_effect=queue_packet, create=True)
        transport.start()
        self.addCleanup(transport.stop)
        live.get_received('/live')
        return live

    def test_notifications_send_and_delete_live_after_read(self):
        live = self.player_socket()
        self.mutate('/admin/notifications', status=302,
                    data={'title': 'Triage notice', 'body': 'Test transmission', 'play_sound': 'on'})
        with app.app_context():
            notification = Notification.query.one().to_dict()
        notification_id = notification['id']
        self.assertEqual((notification['title'], notification['body'], notification['sent_by']),
                         ('Triage notice', 'Test transmission', 1))
        self.assertIs(notification['play_sound'], True)
        self.assertEqual([(event['name'], event['args']) for event in live.get_received('/live')],
                         [('notification', [notification])])
        self.assertEqual(self.player.get('/api/notifications').json['unread'], 1)
        response = self.player.post(f'/api/notifications/{notification_id}/read',
                                    headers=self.csrf_headers(self.player))
        self.assertTrue(response.json['success'])
        self.mutate(f'/api/notifications/{notification_id}/delete')
        self.assertEqual([(event['name'], event['args']) for event in live.get_received('/live')],
                         [('notification_deleted', [{'id': notification_id}])])
        self.assertEqual(self.player.get('/api/notifications').json['notifications'], [])
        with app.app_context():
            self.assertIsNone(db.session.get(Notification, notification_id))
            self.assertIsNone(NotificationRead.query.filter_by(notification_id=notification_id).first())

    def test_docker_settings_save_and_reconnect(self):
        with patch.object(container_orchestrator, 'docker_client', None), \
             patch.object(container_orchestrator, '_client_initialized', True), \
             patch('docker.DockerClient') as docker_client:
            self.mutate('/admin/docker/settings', status=302, data={
                'hostname': 'tcp://engine.invalid:2375', 'allowed_repositories': 'triage/image',
                'max_containers_per_user': '2', 'max_concurrent_containers': '8',
                'max_cpu_percent': '25.0', 'max_memory_mb': '128',
                'container_lifetime_minutes': '12', 'revert_cooldown_minutes': '4',
                'port_range_start': '31000', 'port_range_end': '31007',
                'auto_cleanup_on_solve': 'true', 'cleanup_stale_containers': 'true',
                'stale_container_hours': '3',
            })
            page = self.client.get('/admin/docker/settings')
            self.assertEqual(page.status_code, 200)
            self.assertIn('tcp://engine.invalid:2375', page.text)
            docker_client.assert_called_once_with(base_url='tcp://engine.invalid:2375')
            docker_client.return_value.ping.assert_called_once_with()
        with app.app_context():
            settings = DockerSettings.get_config()
            self.assertEqual((settings.max_containers_per_user, settings.max_concurrent_containers,
                              settings.max_cpu_percent, settings.max_memory_mb), (2, 8, 25, 128))
            self.assertEqual((settings.allowed_repositories, settings.container_lifetime_minutes,
                              settings.revert_cooldown_minutes, settings.port_range_start,
                              settings.port_range_end, settings.stale_container_hours),
                             ('triage/image', 12, 4, 31000, 31007, 3))
            self.assertTrue(settings.auto_cleanup_on_solve and settings.cleanup_stale_containers)

    def create_container(self, name, *, status='running', dynamic_flag=None):
        instance = ContainerInstance(
            user_id=2, challenge_id=1, container_id=name, container_name=name,
            docker_image='triage/image', port=80, session_id=name, status=status,
            expires_at=datetime.utcnow() + timedelta(minutes=10), dynamic_flag=dynamic_flag,
        )
        db.session.add(instance)
        db.session.commit()
        return instance.id

    def test_docker_status_delete_one_and_all(self):
        with app.app_context():
            first = self.create_container('triage-one')
            second = self.create_container('triage-two', status='starting')
        with patch.object(container_orchestrator, 'docker_client') as docker_client:
            one, two = Mock(), Mock()
            docker_client.containers.get.side_effect = {'triage-one': one, 'triage-two': two}.get
            self.mutate(f'/admin/docker/containers/{first}/delete')
            with app.app_context():
                self.assertEqual(db.session.get(ContainerInstance, first).status, 'stopped')
                self.assertEqual(db.session.get(ContainerInstance, second).status, 'starting')
            self.mutate('/admin/docker/containers/delete-all')
            self.assertEqual(docker_client.containers.get.call_args_list,
                             [call('triage-one'), call('triage-two')])
            for container in (one, two):
                container.stop.assert_called_once_with(timeout=10)
                container.remove.assert_called_once_with()
        with app.app_context():
            self.assertEqual({row.status for row in ContainerInstance.query.all()}, {'stopped'})
        page = self.client.get('/admin/docker/status')
        self.assertEqual(page.status_code, 200)
        self.assertNotIn('triage-two', page.text)

    def test_dynamic_flag_verification_and_uniqueness_are_read_only(self):
        with app.app_context():
            challenge = db.session.get(Challenge, 1)
            challenge.docker_enabled = True
            challenge.flag = 'VIT{seed}'
            flag = generate_hmac_flag(1, None, 2, 'VIT')
            instance_id = self.create_container('triage-flag', dynamic_flag=flag)
        for submitted, valid in ((flag, True), ('VIT{wrong}', False)):
            with self.subTest(valid=valid):
                response = self.mutate('/admin/dynamic-flags/verify', json={
                    'container_id': instance_id, 'submitted_flag': submitted,
                })
                self.assertIs(response.json['verification']['valid'], valid)
        result = self.mutate('/admin/dynamic-flags/check-uniqueness').json
        self.assertEqual((result['total_active_containers'], result['unique_flags'],
                          result['duplicates_found']), (1, 1, 0))
        with app.app_context():
            self.assertEqual(db.session.get(ContainerInstance, instance_id).dynamic_flag, flag)
            self.assertEqual(Solve.query.count(), 0)

    def test_backup_create_list_download_and_delete(self):
        base = '/admin/backups/api'
        with TemporaryDirectory(dir='.') as folder, patch.dict(app.config, BACKUP_FOLDER=folder):
            with patch('pymysql.connect') as connect, patch('subprocess.run') as mysqldump:
                cursor = connect.return_value.cursor.return_value
                cursor.fetchall.side_effect = [[('fixture',)], [(7,)], [('id',)]]
                cursor.fetchone.return_value = ('fixture', 'CREATE TABLE `fixture` (`id` INT)')
                created = self.mutate(f'{base}/create', json={}).json['backup']
                connect.assert_called_once()
                mysqldump.assert_not_called()
            name = created['backup_name']
            sql_file = Path(folder) / f'{name}.sql.gz'
            metadata_file = Path(folder) / f'{name}.json'
            self.assertEqual(json.loads(metadata_file.read_text()), created)
            self.assertEqual(self.client.get(f'{base}/list').json['backups'], [created])
            with self.client.get(f'{base}/download/{name}') as response:
                self.assertEqual(response.status_code, 200)
                self.assertIn(f'{name}.sql.gz', response.headers['Content-Disposition'])
                self.assertEqual(response.data, sql_file.read_bytes())
                self.assertIn(b'INSERT INTO `fixture` VALUES (7);', gzip.decompress(response.data))
            self.mutate(f'{base}/delete', json={'backup_name': name})
            self.assertEqual(self.client.get(f'{base}/list').json['backups'], [])
            self.assertFalse(sql_file.exists())
            self.assertFalse(metadata_file.exists())

    def test_ctf_control_schedule_pause_resume_and_clear(self):
        path = '/admin/ctf-control'
        with app.app_context():
            Settings.set('timezone', 'Asia/Kolkata')
        self.setting_form(path, {
            'action': 'set_times', 'start_time': '2030-01-01T10:30', 'end_time': '2030-01-01T12:30',
        }, {'ctf_start_time': datetime(2030, 1, 1, 5), 'ctf_end_time': datetime(2030, 1, 1, 7)})
        self.setting_form(path, {'action': 'pause'}, {'ctf_paused': True})
        self.setting_form(path, {'action': 'resume'}, {'ctf_paused': False})
        self.setting_form(path, {'action': 'clear_times'}, {'ctf_start_time': None, 'ctf_end_time': None})
        self.assertIsNone(self.player.get('/api/competition-status').json['start'])

    def test_ctf_control_scoreboard_settings_persist_and_emit(self):
        live = self.player_socket()
        for enabled in (True, False):
            with self.subTest(frozen=enabled):
                data = {'config_section': 'scoreboard'}
                if enabled:
                    data.update(scoreboard_visible='on', scoreboard_frozen='on')
                self.mutate('/admin/settings/event-config', status=302, data=data,
                            invalidates={'clear_cache': [('scoreboard_visible',), ('scoreboard_snapshot',)]})
                with app.app_context():
                    self.assertIs(Settings.get('scoreboard_visible'), enabled)
                    self.assertEqual(bool(Settings.get('scoreboard_snapshot')), enabled)
                received = {event['name']: event['args'] for event in live.get_received('/live')}
                self.assertEqual(received, {
                    'scoreboard_visibility': [{'visible': enabled}],
                    'scoreboard_freeze': [{'frozen': enabled}],
                })

    def test_event_scoring_and_logo_settings(self):
        with TemporaryDirectory(dir='.') as folder, patch.dict(app.config, LOGO_UPLOAD_FOLDER=folder):
            expected = {
                'ctf_name': 'Triage event', 'event_subtitle': 'Triage subtitle',
                'ctf_description': 'Triage description', 'first_blood_bonus': 25,
                'decay_function': 'parabolic',
            }
            self.setting_form('/admin/settings/event-config', {
                **expected, 'config_section': 'event', 'ctf_logo': (BytesIO(_png()), 'logo.png'),
            }, expected, keys=[*expected, 'ctf_logo'], scoreboard=True)
            with app.app_context():
                logo = Settings.get('ctf_logo')
            with self.client.get(f'/uploads/{logo}') as response:
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.data[1:4] == b'PNG')

    def test_appearance_and_system_settings(self):
        self.setting_form('/admin/settings/appearance', {
            'site_theme': 'neon', 'site_font': 'georgia',
        }, {'site_theme': 'neon', 'site_font': 'georgia'})
        with patch('services.backup_scheduler.backup_scheduler') as scheduler:
            self.setting_form('/admin/update-system-settings', {
                'timezone': 'Asia/Kolkata', 'backup_frequency': 'daily',
            }, {'timezone': 'Asia/Kolkata', 'backup_frequency': 'daily'})
            scheduler.reschedule.assert_called_once_with()
