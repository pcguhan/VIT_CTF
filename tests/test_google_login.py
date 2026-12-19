import unittest
import tempfile
from pathlib import Path
from openpyxl import Workbook
from types import SimpleNamespace
from unittest.mock import patch

from tests.ui_fixture import app, seed
from sqlalchemy import create_engine, inspect, text
from models import db
from models.user import User
from routes.auth import oauth
from redis.exceptions import ConnectionError as RedisConnectionError
from services.cache import cache_service
from scripts.individual_schema import ensure_individual_schema


class GoogleLogin(unittest.TestCase):
    def setUp(self):
        seed()
        app.config.update(GOOGLE_CLIENT_ID='fixture', GOOGLE_CLIENT_SECRET='fixture',
                          GOOGLE_REDIRECT_URI='http://localhost/auth/google/callback')
        self.addCleanup(app.config.update, GOOGLE_CLIENT_ID='', GOOGLE_CLIENT_SECRET='', GOOGLE_REDIRECT_URI='')
        self.client = app.test_client()

    def callback(self, **overrides):
        claims = dict(sub='google-1', email='student@vitstudent.ac.in',
                      hd='vitstudent.ac.in', email_verified=True, name='VIT Student')
        claims.update(overrides)
        with app.app_context():
            client = oauth.create_client('google')
        with patch.object(client, 'authorize_access_token', return_value={'userinfo': claims}):
            return self.client.get('/auth/google/callback')

    def test_verified_student_keeps_identity_when_email_changes(self):
        self.assertEqual(self.callback().location, '/guide')
        self.assertEqual(self.client.get('/api/session').json['user']['username'], 'student')
        csrf = self.client.get('/api/session').json['csrf_token']
        self.client.post('/logout', headers={'X-CSRF-Token': csrf})
        self.assertEqual(self.callback(email='renamed@vitstudent.ac.in').location, '/guide')
        user = self.client.get('/api/session').json['user']
        self.assertEqual(user['username'], 'student')
        self.assertEqual(user['email'], 'renamed@vitstudent.ac.in')
        self.assertFalse(user['is_admin'])

    def test_guide_is_home_even_when_sign_in_starts_at_a_challenge(self):
        with self.client.session_transaction() as session:
            session['google_next'] = '/challenges/1'
        self.assertEqual(self.callback().location, '/guide')
        self.assertEqual(self.client.get('/').location, '/guide')
        guide = self.client.get('/guide').text
        self.assertIn('System requirements', guide)
        self.assertLess(guide.index('>Guide</a>'), guide.index('>Challenges</a>'))

    def test_logout_revokes_copied_cookie_without_signing_out_another_session(self):
        self.callback()
        cookie_name = app.config['SESSION_COOKIE_NAME']
        stolen = self.client.get_cookie(cookie_name).value
        second = app.test_client()
        first_client = self.client
        self.client = second
        self.callback()
        self.client = first_client
        csrf = self.client.get('/api/session').json['csrf_token']
        self.assertEqual(self.client.post('/logout', headers={'X-CSRF-Token': csrf}).status_code, 302)
        replay = app.test_client()
        replay.set_cookie(cookie_name, stolen)
        self.assertIsNone(replay.get('/api/session').json['user'])
        self.assertIsNotNone(second.get('/api/session').json['user'])

    def test_session_registry_failure_fails_closed(self):
        self.callback()
        with patch.object(cache_service.redis_client, 'get', side_effect=RedisConnectionError('unavailable')):
            self.assertIsNone(self.client.get('/api/session').json['user'])

    def test_logout_failure_does_not_claim_session_was_revoked(self):
        self.callback()
        csrf = self.client.get('/api/session').json['csrf_token']
        with patch.object(cache_service.redis_client, 'delete', side_effect=RedisConnectionError('unavailable')):
            result = self.client.post('/logout', headers={'X-CSRF-Token': csrf})
        self.assertEqual(result.status_code, 503)
        self.assertIsNotNone(self.client.get('/api/session').json['user'])

    def test_domain_host_and_verification_are_all_required(self):
        for overrides in (
            {'email': 'student@gmail.com'},
            {'email': 'student@vitstudent.ac.in.example.com'},
            {'hd': None}, {'hd': 'example.com'}, {'email_verified': False}, {'sub': ''},
        ):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.callback(**overrides).location, '/login')
                self.assertIsNone(self.client.get('/api/session').json['user'])

    def test_registration_number_becomes_username_on_sign_in(self):
        self.assertEqual(self.callback().location, '/guide')
        csrf = self.client.get('/api/session').json['csrf_token']
        self.client.post('/logout', headers={'X-CSRF-Token': csrf})
        self.assertEqual(self.callback(name='Student Name (24bce1234)').location, '/guide')
        self.assertEqual(self.client.get('/api/session').json['user']['username'], '24BCE1234')

    def test_registration_number_collision_does_not_prevent_sign_in(self):
        with app.app_context():
            db.session.add(User(username='24BCE1234', email='other@vitstudent.ac.in'))
            db.session.commit()
        self.assertEqual(self.callback(name='Student Name (24BCE1234)').location, '/guide')
        self.assertTrue(self.client.get('/api/session').json['user']['username'].startswith('24BCE1234-'))

    def test_legacy_link_resets_role_and_config_controls_bootstrap(self):
        with app.app_context():
            old = User(username='existing', email='student@vitstudent.ac.in', admin_granted=True)
            db.session.add(old)
            db.session.commit()
            old_id = old.id
        self.assertEqual(self.callback().location, '/guide')
        user = self.client.get('/api/session').json['user']
        self.assertEqual(user['id'], old_id)
        self.assertFalse(user['is_admin'])

        self.client = app.test_client()
        app.config['GOOGLE_ADMIN_EMAILS'] = frozenset({'organizer@vitstudent.ac.in'})
        self.assertEqual(self.callback(sub='organizer', email='organizer@vitstudent.ac.in').location, '/admin/')
        self.assertTrue(self.client.get('/api/session').json['user']['is_admin'])

    def test_admin_can_return_to_a_requested_admin_page(self):
        with self.client.session_transaction() as session:
            session['google_next'] = '/admin/challenges'
        result = self.callback(sub='fixture-admin', email='admin@vitstudent.ac.in')
        self.assertEqual(result.location, '/admin/challenges')

    def test_unbound_session_disabled_user_and_missing_oauth_state_cannot_authenticate(self):
        with self.client.session_transaction() as session:
            session['_user_id'] = '1'
        self.assertIsNone(self.client.get('/api/session').json['user'])
        self.assertEqual(self.client.get('/auth/google/callback?code=untracked&state=unknown').location, '/login')
        self.assertIsNone(self.client.get('/api/session').json['user'])
        with app.app_context():
            db.session.get(User, 2).is_active = False
            db.session.commit()
        self.assertEqual(self.callback(sub='fixture-player', email='player@vitstudent.ac.in').location, '/login')
        self.assertIsNone(self.client.get('/api/session').json['user'])

    def test_staff_is_participant_even_if_admin_configured_or_previously_granted(self):
        with app.app_context():
            db.session.add(User(username='staff', email='staff@vit.ac.in', google_sub='staff-sub', admin_granted=True))
            db.session.commit()
        app.config['GOOGLE_ADMIN_EMAILS'] = frozenset({'staff@vit.ac.in'})
        self.assertEqual(self.callback(sub='staff-sub', email='staff@vit.ac.in', hd='vit.ac.in').location, '/guide')
        self.assertFalse(self.client.get('/api/session').json['user']['is_admin'])

    def test_student_workbook_enforced_for_login_and_existing_sessions(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'allowed.xlsx'
            def write(*rows):
                book = Workbook()
                for value in rows:
                    book.active.append([value])
                book.save(path)
            write('email', 'student@vitstudent.ac.in')
            old = app.config['LOGIN_ALLOWLIST_PATH']
            app.config['LOGIN_ALLOWLIST_PATH'] = str(path)
            self.addCleanup(app.config.__setitem__, 'LOGIN_ALLOWLIST_PATH', old)
            self.assertEqual(self.callback().location, '/guide')
            write('email', 'other@vitstudent.ac.in')
            self.assertIsNone(self.client.get('/api/session').json['user'])
            self.assertEqual(self.callback().location, '/login')
            self.assertIn('This account cannot sign in. Contact an administrator',
                          str(self.client.get('/api/session?messages=1').json['messages']))
            write('email', '*@vitstudent.ac.in')
            self.assertEqual(self.callback().location, '/guide')
            path.unlink()
            self.assertIsNone(self.client.get('/api/session').json['user'])

    def test_removed_student_sessions_and_socket_are_revoked_without_affecting_others(self):
        from services import login_policy_monitor
        from services.websocket import socketio
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'allowed.xlsx'
            def write(*values):
                book = Workbook()
                for value in values:
                    book.active.append([value])
                book.save(path)
            write('student@vitstudent.ac.in', 'other@vitstudent.ac.in')
            old_path = app.config['LOGIN_ALLOWLIST_PATH']
            app.config['LOGIN_ALLOWLIST_PATH'] = str(path)
            self.addCleanup(app.config.__setitem__, 'LOGIN_ALLOWLIST_PATH', old_path)
            login_policy_monitor._last_entries = None
            self.assertEqual(self.callback().location, '/guide')
            removed = self.client
            socket = socketio.test_client(app, flask_test_client=removed, namespace='/live')
            self.assertTrue(socket.is_connected('/live'))
            other = app.test_client()
            self.client = other
            self.assertEqual(self.callback(sub='other', email='other@vitstudent.ac.in').location, '/guide')
            staff = app.test_client()
            self.client = staff
            self.assertEqual(self.callback(sub='staff', email='staff@vit.ac.in', hd='vit.ac.in').location, '/guide')
            with app.app_context():
                login_policy_monitor.reconcile()
            write('other@vitstudent.ac.in')
            with app.app_context():
                login_policy_monitor.reconcile()
            self.assertFalse(socket.is_connected('/live'))
            self.assertIsNone(removed.get('/api/session').json['user'])
            self.assertIsNotNone(other.get('/api/session').json['user'])
            self.assertIsNotNone(staff.get('/api/session').json['user'])
            write('student@vitstudent.ac.in', 'other@vitstudent.ac.in')
            with app.app_context():
                login_policy_monitor.reconcile()
            self.assertIsNone(removed.get('/api/session').json['user'])
            self.assertIsNotNone(other.get('/api/session').json['user'])
            self.assertIsNotNone(staff.get('/api/session').json['user'])

    def test_workbook_monitor_only_parses_when_file_changes(self):
        from services import login_policy_monitor as monitor
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'allowed.xlsx'
            def write(value):
                book = Workbook()
                book.active.append([value])
                book.save(path)
            write('student@vitstudent.ac.in')
            old_path = app.config['LOGIN_ALLOWLIST_PATH']
            app.config['LOGIN_ALLOWLIST_PATH'] = str(path)
            self.addCleanup(app.config.__setitem__, 'LOGIN_ALLOWLIST_PATH', old_path)
            monitor._last_signature = None
            monitor._last_entries = None
            with app.app_context(), patch.object(monitor, 'read_entries', wraps=monitor.read_entries) as read:
                monitor.reconcile()
                monitor.reconcile()
                self.assertEqual(read.call_count, 1)
                monitor.reconcile(force=True)
                self.assertEqual(read.call_count, 2)
                write('different@vitstudent.ac.in')
                monitor.reconcile()
                self.assertEqual(read.call_count, 3)

    def test_admin_grant_flag_does_not_authorize_and_dashboard_cannot_grant(self):
        with app.app_context():
            db.session.get(User, 2).admin_granted = True
            db.session.commit()
        self.assertEqual(self.callback(sub='fixture-player', email='player@vitstudent.ac.in').location, '/guide')
        self.assertFalse(self.client.get('/api/session').json['user']['is_admin'])
        self.client = app.test_client()
        self.assertEqual(self.callback(sub='fixture-admin', email='admin@vitstudent.ac.in').location, '/admin/')
        csrf = self.client.get('/api/session').json['csrf_token']
        self.assertEqual(self.client.post('/admin/users/2/toggle-admin', headers={'X-CSRF-Token': csrf}).status_code, 403)

    def test_legacy_login_and_team_endpoints_are_gone(self):
        self.assertEqual(self.client.post('/login', data={'username': 'preview-admin'}).status_code, 405)
        for path in ('/register', '/forgot-password', '/setup/', '/teams/', '/admin/flag-abuse',
                     '/admin/cheating-detection/analyze'):
            self.assertEqual(self.client.get(path).status_code, 404)

    def test_legacy_schema_upgrade_retains_user_and_is_idempotent(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        seed_value = 'a' * 48
        challenge_flags = [
            {'id': 1, 'docker': True, 'flag': f'CYS{{{seed_value}}}'},
            {'id': 2, 'docker': False, 'flag': f'CYS{{{seed_value}}}'},
            {'id': 3, 'docker': True, 'flag': f'CYS{{{seed_value}}}'},
            {'id': 4, 'docker': True, 'flag': f'cys{{{seed_value}}}'},
            {'id': 5, 'docker': True, 'flag': f'CYS_CUSTOM{{{seed_value}}}'},
            {'id': 6, 'docker': True, 'flag': 'CYS{static_answer}'},
        ]
        with engine.begin() as connection:
            connection.execute(text('CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, password_hash TEXT NOT NULL)'))
            connection.execute(text("INSERT INTO users VALUES (1, 'student@vitstudent.ac.in', 'old-hash')"))
            connection.execute(text('CREATE TABLE flag_abuse_attempts (id INTEGER PRIMARY KEY)'))
            connection.execute(text('CREATE TABLE challenges (id INTEGER PRIMARY KEY, docker_enabled BOOLEAN, flag TEXT)'))
            connection.execute(text('CREATE TABLE challenge_flags (id INTEGER PRIMARY KEY, challenge_id INTEGER, flag_value TEXT, flag_label TEXT)'))
            connection.execute(text('INSERT INTO challenges VALUES (:id, :docker, :flag)'), challenge_flags)
            connection.execute(text("INSERT INTO challenge_flags VALUES (1, 3, :flag, 'Primary Flag')"),
                               {'flag': challenge_flags[2]['flag']})
        with patch('scripts.individual_schema.db', SimpleNamespace(engine=engine)), \
                patch('scripts.individual_schema.Settings.get', return_value=None):
            ensure_individual_schema()
            ensure_individual_schema()
        schema = inspect(engine)
        self.assertEqual({column['name'] for column in schema.get_columns('users')}, {'id', 'email', 'google_sub'})
        self.assertTrue(any(index['unique'] and index['column_names'] == ['google_sub']
                            for index in schema.get_indexes('users')))
        self.assertFalse(schema.has_table('flag_abuse_attempts'))
        with engine.connect() as connection:
            self.assertEqual(connection.execute(text('SELECT email FROM users WHERE id=1')).scalar(),
                             'student@vitstudent.ac.in')
            self.assertEqual(connection.execute(text('SELECT flag FROM challenges ORDER BY id')).scalars().all(),
                             [f'VIT{{{seed_value}}}', *(row['flag'] for row in challenge_flags[1:])])
            self.assertEqual(connection.execute(text('SELECT flag_value FROM challenge_flags')).scalar(),
                             challenge_flags[2]['flag'])
