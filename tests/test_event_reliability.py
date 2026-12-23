"""Behavioral regressions for request bounds, event access, lifecycle and recovery sets."""
import json
import io
import os
import tarfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from tests.ui_fixture import app, seed, register_test_session
from models import db
from models.container import ContainerInstance
from models.settings import DockerSettings
from services.container_manager import container_orchestrator
from services.container_reconciliation import reconcile_containers
from services.websocket import socketio, WebSocketService
from scripts.backup_sets import delete_set, prune, upload_archive


class RequestAndAudience(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()

    def test_anonymous_oversize_form_is_rejected_before_authentication(self):
        response = self.client.post('/logout', data={'text': 'x' * (1024 * 1024 + 1)})
        self.assertEqual(response.status_code, 413)

    def test_oversize_multipart_text_and_part_count(self):
        with self.client.session_transaction() as session:
            session['_user_id'] = '2:fixture-player'
            register_test_session(session)
        response = self.client.post('/logout', data={'text': 'x' * (1024 * 1024 + 1)},
                                    content_type='multipart/form-data')
        self.assertEqual(response.status_code, 413)
        response = self.client.post('/logout', data={f'field{i}': 'x' for i in range(201)},
                                    content_type='multipart/form-data')
        self.assertEqual(response.status_code, 413)

    def test_anonymous_socket_receives_no_announcements_or_challenge_updates(self):
        anonymous = socketio.test_client(app, namespace='/live')
        anonymous.get_received('/live')
        with self.client.session_transaction() as session:
            session['_user_id'] = '2:fixture-player'
            register_test_session(session)
        participant = socketio.test_client(app, namespace='/live', flask_test_client=self.client)
        participant.get_received('/live')
        try:
            with app.app_context():
                WebSocketService.emit_notification({'title': 'Private announcement'})
                WebSocketService.emit_notification_deleted(3)
                WebSocketService.emit_challenge_update({'name': 'Hidden challenge', 'id': 3})
            self.assertEqual(anonymous.get_received('/live'), [])
            events = participant.get_received('/live')
            self.assertEqual({e['name'] for e in events}, {'notification', 'notification_deleted', 'challenge_update'})
            self.assertNotIn('Hidden challenge', json.dumps(events))
        finally:
            participant.disconnect(namespace='/live')
            anonymous.disconnect(namespace='/live')

    def authenticated_socket(self):
        with self.client.session_transaction() as session:
            session['_user_id'] = '2:fixture-player'
            register_test_session(session)
            token = session['login_session_id']
        return socketio.test_client(app, namespace='/live', flask_test_client=self.client), token

    def test_expired_login_cannot_remain_in_broadcast_room(self):
        from services.cache import cache_service
        live, token = self.authenticated_socket()
        with app.app_context():
            cache_service.redis_client.delete('auth:session:' + token)
            WebSocketService.emit_notification({'title': 'Protected'})
        self.assertFalse(live.is_connected(namespace='/live'))

    def test_deactivated_account_cannot_remain_in_broadcast_room(self):
        from models.user import User
        live, _ = self.authenticated_socket()
        with app.app_context():
            db.session.get(User, 2).is_active = False
            db.session.commit()
            WebSocketService.emit_notification({'title': 'Protected'})
        self.assertFalse(live.is_connected(namespace='/live'))

    def test_exclusive_access_change_removes_blocked_socket(self):
        from services.exclusive_access import set_enabled
        live, _ = self.authenticated_socket()
        with app.app_context():
            set_enabled(True)
            WebSocketService.emit_notification({'title': 'Protected'})
        self.assertFalse(live.is_connected(namespace='/live'))


class Lifecycle(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = MagicMock()
        self.enterContext(patch.object(container_orchestrator, 'docker_client', self.client))
        self.enterContext(patch.object(container_orchestrator, '_ensure_docker_client'))
        with app.app_context():
            DockerSettings.get_config()
            row = ContainerInstance(user_id=2, challenge_id=1, container_id='real-id',
                container_name='ctf-challenge-fixture', docker_image='fixture', port=30000,
                host_port=30000, session_id='fixture-session', status='running',
                expires_at=datetime.utcnow() + timedelta(minutes=10))
            db.session.add(row)
            db.session.commit()
            self.row_id = row.id

    def test_failed_removal_retains_active_reservation_then_can_retry(self):
        self.client.containers.get.return_value.remove.side_effect = RuntimeError('Docker unavailable')
        with app.app_context():
            self.assertFalse(container_orchestrator.retire_instance(self.row_id, 'running'))
            row = db.session.get(ContainerInstance, self.row_id)
            self.assertEqual(row.status, 'stopping')
            self.assertTrue(row.is_active())
            self.client.containers.get.return_value.remove.side_effect = None
            self.assertTrue(container_orchestrator.retire_instance(self.row_id, 'stopping'))
            self.assertEqual(db.session.get(ContainerInstance, self.row_id).status, 'stopped')

    def test_challenge_deletion_failure_preserves_scores_and_challenge(self):
        from models.challenge import Challenge
        from models.submission import Solve
        self.client.containers.get.return_value.remove.side_effect = RuntimeError('Docker unavailable')
        with app.app_context():
            db.session.add(Solve(user_id=2, challenge_id=1, points_earned=100))
            db.session.commit()
        browser = app.test_client()
        with browser.session_transaction() as session:
            session['_user_id'] = '1:fixture-admin'
            session['_csrf_token'] = 'delete-regression'
            register_test_session(session)
        response = browser.post('/admin/labs/1/delete', headers={'X-CSRF-Token': 'delete-regression'})
        self.assertEqual(response.status_code, 503)
        with app.app_context():
            self.assertIsNotNone(db.session.get(Challenge, 1))
            self.assertEqual(Solve.query.filter_by(challenge_id=1).count(), 1)
            self.assertEqual(db.session.get(ContainerInstance, self.row_id).status, 'stopping')

    def test_cleanup_does_not_retire_recent_start_without_real_id(self):
        with app.app_context():
            row = db.session.get(ContainerInstance, self.row_id)
            row.status, row.container_id = 'starting', 'starting_fixture'
            db.session.commit()
        self.client.containers.list.return_value = []
        reconcile_containers(app)
        self.client.containers.get.assert_not_called()
        with app.app_context():
            self.assertEqual(db.session.get(ContainerInstance, self.row_id).status, 'starting')

    def test_stale_observation_does_not_retire_changed_instance(self):
        with app.app_context():
            self.assertFalse(container_orchestrator.retire_instance(self.row_id, 'starting'))
        self.client.containers.get.assert_not_called()

    def test_settings_validation_is_atomic(self):
        from routes.admin import apply_docker_limits
        with app.app_context():
            settings = DockerSettings.get_config()
            previous = settings.max_memory_mb
            error = apply_docker_limits(settings, {'max_memory_mb': '128', 'port_range_end': 'not-a-port'})
            self.assertTrue(error)
            self.assertEqual(settings.max_memory_mb, previous)
            self.assertTrue(apply_docker_limits(settings, {'port_range_start': '40000', 'port_range_end': '30000'}))
            self.assertIsNone(apply_docker_limits(settings, {'max_memory_mb': '0', 'revert_cooldown_minutes': '0'}))
            self.assertEqual(settings.max_memory_mb, 0)

    def launch_fixture(self):
        from models.challenge import Challenge
        self.client.images.get.return_value = SimpleNamespace(attrs={'Config': {'ExposedPorts': {'80/tcp': {}}}})
        container = MagicMock(id='new-container', short_id='new-container')
        container.name = 'new-container'
        with app.app_context():
            challenge = db.session.get(Challenge, 1)
            challenge.docker_enabled, challenge.docker_image = True, 'fixture/image'
            db.session.commit()
        return container

    def test_external_port_conflict_retries_a_different_reservation(self):
        from docker.errors import APIError, NotFound
        container = self.launch_fixture()
        self.client.containers.run.side_effect = [APIError('port is already allocated'), container]
        self.client.containers.get.side_effect = NotFound('partial container absent')
        with app.app_context():
            result = container_orchestrator.start_container(1, 1, '127.0.0.1')
            self.assertTrue(result['success'], result)
        calls = self.client.containers.run.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertNotEqual(calls[0].kwargs['ports'], calls[1].kwargs['ports'])

    def test_cancelled_start_cannot_be_confirmed_running(self):
        container = self.launch_fixture()
        def launch(*args, **kwargs):
            row = ContainerInstance.query.filter_by(container_name=kwargs['name']).one()
            row.status = 'stopped'
            db.session.commit()
            return container
        self.client.containers.run.side_effect = launch
        with app.app_context():
            result = container_orchestrator.start_container(1, 1, '127.0.0.1')
            self.assertFalse(result['success'])
            self.assertEqual(ContainerInstance.query.filter_by(user_id=1, status='running').count(), 0)
        container.remove.assert_called_once_with(force=True)


class RecoverySets(unittest.TestCase):
    def test_manual_deletion_cannot_race_a_running_backup(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            dump = folder / 'backup_fixture.sql.gz'
            dump.write_bytes(b'sql')
            lock = folder / '.hourly.lock'
            lock.write_text('0')
            with lock.open('r+') as handle:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX)
                try:
                    with self.assertRaises(RuntimeError):
                        delete_set(folder, 'backup_fixture')
                    self.assertTrue(dump.exists())
                finally:
                    if os.name == 'nt':
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(handle, fcntl.LOCK_UN)

    def test_restore_supports_hourly_and_manual_archive_layouts(self):
        from scripts.restore_uploads import restore
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            target = folder / 'uploads'
            target.mkdir()
            for prefix in ('', 'uploads/'):
                (target / '.old-file').write_text('old')
                filename = folder / 'archive.tar.gz'
                with tarfile.open(filename, 'w:gz') as archive:
                    member = tarfile.TarInfo(prefix + 'avatar.png')
                    member.size = 5
                    archive.addfile(member, io.BytesIO(b'image'))
                restore(filename, target)
                self.assertEqual((target / 'avatar.png').read_bytes(), b'image')
                self.assertFalse((target / '.old-file').exists())
                self.assertFalse((target / 'uploads').exists())

    def test_restore_rejects_unsafe_archive_before_removing_current_files(self):
        from scripts.restore_uploads import restore
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            target = folder / 'uploads'
            target.mkdir()
            (target / 'preserve').write_text('current')
            filename = folder / 'archive.tar'
            with tarfile.open(filename, 'w') as archive:
                member = tarfile.TarInfo('../outside')
                archive.addfile(member, io.BytesIO())
            with self.assertRaises(ValueError):
                restore(filename, target)
            self.assertEqual((target / 'preserve').read_text(), 'current')

    def test_sql_values_use_database_driver_escaping(self):
        from services.sql_backup import dump_value
        from pymysql.connections import Connection
        connection = Connection(defer_connect=True, charset='utf8mb4')
        connection.server_status = 0
        text = "name with \\ and ' quote\nnext line"
        self.assertEqual(dump_value(connection, text), connection.escape(text))
        self.assertEqual(dump_value(connection, None), 'NULL')
        self.assertEqual(dump_value(connection, 7), '7')

    def test_retention_and_manual_deletion_preserve_shared_archive(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            archive = 'backup_hourly_20260101_000000_uploads.tar.gz'
            (folder / archive).write_bytes(b'archive')
            for name in ('backup_hourly_20260101_000000', 'backup_hourly_20260101_010000'):
                (folder / f'{name}.sql.gz').write_bytes(b'sql')
                (folder / f'{name}.json').write_text(json.dumps({'upload_archive': archive}))
            prune(folder, 1, 0)
            self.assertTrue((folder / archive).exists())
            name = 'backup_hourly_20260101_010000'
            self.assertEqual(upload_archive(folder, name), folder / archive)
            delete_set(folder, name)
            prune(folder, 0, 0)
            self.assertFalse((folder / archive).exists())

    def test_archive_reference_cannot_escape_backup_directory(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / 'backup_test.json').write_text(json.dumps({'upload_archive': '../outside.tar.gz'}))
            with self.assertRaises(ValueError):
                upload_archive(folder, 'backup_test')
