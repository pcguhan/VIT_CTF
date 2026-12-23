import re
import unittest
from datetime import datetime, timedelta
from flask import url_for
from werkzeug.exceptions import InternalServerError
from tests.ui_fixture import seed, app, Settings



def _png():
    from io import BytesIO
    from PIL import Image
    out = BytesIO()
    Image.new('RGB', (8, 8), (10, 20, 30)).save(out, 'PNG')
    return out.getvalue()

class UIFlows(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()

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

    def test_public_pages_and_assets(self):
        for path in ['/', '/login', '/guide', '/api/session', '/static/js/app.js', '/static/js/notifications.js', '/static/js/scoreboard.js', '/static/css/cyberarena.css', '/static/images/brand/favicon.svg', '/static/images/brand/wordmark-navy.png', '/static/images/brand/wordmark-light.png', '/static/images/cyscom-logo.webp', '/static/vendor/bootstrap.min.css', '/static/img/vit-logo.webp', '/static/css/brand.css', '/favicon.ico']:
            with self.subTest(path=path):
                with self.client.get(path) as response:
                    self.assertEqual(response.status_code, 200)
        about = self.client.get('/about')
        self.assertEqual(about.status_code, 301)
        self.assertEqual(about.headers['Location'], '/guide')
        error_response = self.client.get('/requirements')
        self.assertEqual(error_response.status_code, 404)
        error_page = error_response.text
        self.assertIn('class="ca-empty error-page"', error_page)
        with self.client.get('/static/css/cyberarena.css') as response:
            stylesheet = response.text
        self.assertIn('[data-mode="light"]', stylesheet)
        self.assertIn('[data-mode="dark"]', stylesheet)
        self.assertIn('--bs-body-bg: var(--ca-bg)', stylesheet)
        with app.test_request_context('/error-preview'):
            response = app.make_response(app.handle_http_exception(InternalServerError()))
            self.assertEqual(response.status_code, 500)
            self.assertIn('class="ca-empty error-page"', response.get_data(as_text=True))
        home = self.client.get('/').text
        self.assertNotIn('themeSelect', home)
        self.assertNotIn('github.com', home)
        self.assertNotIn('discipline-list', home)
        for path in ['/scoreboard/', '/scoreboard/api/data', '/scoreboard/api/top/3']:
            self.assertEqual(self.client.get(path).status_code, 302)
        for name in app.jinja_env.list_templates():
            app.jinja_env.get_template(name)

    def test_player_pages(self):
        self.login()
        for path in ['/', '/guide', '/labs/', '/labs/1', '/profile', '/labs/api/catalog', '/labs/1/api', '/scoreboard/', '/api/notifications']:
            with self.subTest(path=path):
                response = self.client.get(path, follow_redirects=True)
                self.assertEqual(response.status_code, 200, response.text[:200])

    def test_missing_react_build_uses_html_fallbacks(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from flask import template_rendered

        rendered = []
        def record_template(sender, template, **extra):
            rendered.append(template.name)

        with TemporaryDirectory() as missing_build, patch.dict(app.config, {
            'SERVE_ARENA': True, 'ARENA_DIST': missing_build,
        }), template_rendered.connected_to(record_template, app):
            for path, template in [('/', 'index.html'), ('/login', 'login.html'),
                                   ('/guide', 'about.html')]:
                with self.subTest(path=path):
                    rendered.clear()
                    self.assertEqual(self.client.get(path).status_code, 200)
                    self.assertIn(template, rendered)
            self.assertEqual(self.client.get('/labs/').status_code, 302)
            self.login()
            for path, template in [('/labs/', 'challenges.html'),
                                   ('/labs/1', 'challenge_detail.html'),
                                   ('/scoreboard/', 'scoreboard.html'),
                                   ('/profile', 'profile.html')]:
                with self.subTest(path=path):
                    rendered.clear()
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(template, rendered)
                    assets = re.findall(r'(?:src|href)="(/static/[^"?#]+)', response.text)
                    for asset in set(assets):
                        with self.client.get(asset) as asset_response:
                            self.assertEqual(asset_response.status_code, 200, asset)

    def test_admin_pages(self):
        self.login(admin=True)
        endpoints = ['admin.dashboard', 'admin.manage_challenges', 'admin.create_challenge', 'admin.manage_users', 'admin.manage_notifications', 'admin.hint_logs', 'admin.dynamic_flags_monitor', 'admin.docker_settings', 'admin.docker_status', 'admin.backups', 'admin.settings', 'admin.ctf_control', 'admin.submissions']
        with app.test_request_context():
            paths = [url_for(endpoint) for endpoint in endpoints] + [
                url_for('admin.edit_challenge', challenge_id=1),
                url_for('admin.user_activity', user_id=2),
            ]
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path, follow_redirects=True)
                self.assertEqual(response.status_code, 200, response.text[:200])
                self.assertIn('aria-label="Admin console"', response.text)
                if path == '/admin/settings':
                    self.assertIn('name="site_font"', response.text)

    def test_flag_and_hint_requests_accept_csrf(self):
        self.login()
        token = self.token('/labs/1')
        headers = {'X-CSRF-Token': token}
        response = self.client.post('/hints/1/unlock', headers=headers)
        self.assertTrue(response.json['success'], response.json)
        response = self.client.post('/labs/1/submit', data={'flag': 'incorrect'}, headers=headers)
        self.assertFalse(response.json['success'])
        response = self.client.post('/labs/1/submit', data={'flag': 'VIT{local_preview}'}, headers=headers)
        self.assertTrue(response.json['success'], response.json)
        self.assertEqual(self.client.get('/scoreboard/api/data').json[0]['score'], 100)

    def test_dynamic_container_flags_are_scoped_to_the_participant(self):
        from models import db
        from models.challenge import Challenge
        from services.container_manager import container_orchestrator

        with app.app_context():
            challenge = db.session.get(Challenge, 1)
            challenge.docker_enabled = True
            player_flag = container_orchestrator._generate_dynamic_flag(challenge, user_id=2)
            other_flag = container_orchestrator._generate_dynamic_flag(challenge, user_id=1)
            self.assertNotEqual(player_flag, other_flag)
            self.assertIsNotNone(challenge.check_flag(player_flag, user_id=2))
            self.assertIsNone(challenge.check_flag(other_flag, user_id=2))

    def test_countdown_and_event_status(self):
        self.login()
        with app.app_context():
            Settings.set('ctf_start_time', datetime.utcnow() + timedelta(hours=1), 'datetime')
        self.assertFalse(self.client.get('/api/event-status').json['started'])
        response = self.client.get('/scoreboard/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('/api/event-status', response.text)

    def test_leaderboard_visibility_applies_to_rest_and_live_updates(self):
        self.login()
        from services.websocket import socketio, WebSocketService
        with app.app_context():
            Settings.set('scoreboard_visible', False, 'bool')
        self.assertEqual(self.client.get('/scoreboard/api/data').json, [])
        self.assertEqual(self.client.get('/scoreboard/api/top/3').json, [])
        # Exercise the socket handler with the same Flask login contexts as transport clients.
        from unittest.mock import patch
        from services.websocket import handle_request_scoreboard
        from flask_login import login_user
        from models.user import User
        with app.test_request_context(), patch('services.websocket.emit') as emit:
            handle_request_scoreboard()
            emit.assert_called_once_with('scoreboard_update', [])
        self.client.post('/logout', headers={'X-CSRF-Token': self.client.get('/api/session').json['csrf_token']})
        self.login(admin=True)
        self.assertEqual([row['id'] for row in self.client.get('/scoreboard/api/data').json], [2])
        with app.test_request_context(), patch('services.websocket.emit') as emit:
            login_user(User.query.filter_by(google_sub='fixture-admin').first())
            handle_request_scoreboard()
            self.assertEqual([row['id'] for row in emit.call_args.args[1]], [2])
        with app.app_context(), patch.object(socketio, 'emit') as emit:
            WebSocketService.emit_scoreboard_update([{'name': 'Private ranking'}])
            self.assertEqual(emit.call_args.kwargs.get('to'), 'scoreboard_admin')

    def test_top_rankings_do_not_truncate_the_full_leaderboard(self):
        self.login()
        from models import db
        from models.user import User
        with app.app_context():
            db.session.add(User(username='third', email='third@vitstudent.ac.in'))
            db.session.commit()
        self.assertEqual(len(self.client.get('/scoreboard/api/top/1').json), 1)
        self.assertEqual(len(self.client.get('/scoreboard/api/data').json), 2)

    def test_notification_read_action(self):
        from models import db
        from models.notification import Notification
        with app.app_context():
            notification = Notification(title='Event notice', body='Challenge updated.')
            db.session.add(notification)
            db.session.commit()
        self.login()
        self.assertEqual(self.client.get('/api/notifications').json['unread'], 1)
        result = self.client.post('/api/notifications/1/read', headers={'X-CSRF-Token': self.token('/profile')})
        self.assertTrue(result.json['success'])
        self.assertEqual(self.client.get('/api/notifications').json['unread'], 0)

    def test_admin_appearance_and_logo_can_be_saved_locally(self):
        from io import BytesIO
        from tempfile import TemporaryDirectory
        self.login(admin=True)
        visitor = app.test_client()
        with app.app_context():
            Settings.set('site_theme', 'forest')
            Settings.set('custom_background_enabled', True, 'bool')
            Settings.set('custom_background_css', 'body { background: red; }')
        self.assertIn('data-palette="navy" data-font="inter"', visitor.get('/').text)
        self.assertEqual(visitor.get('/api/session').json['event']['theme'], 'navy')

        token = self.token('/admin/settings')
        response = self.client.post('/admin/settings/appearance', data={
            'csrf_token': token,
            'site_theme': 'neon',
            'site_font': 'georgia',
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn('data-palette="neon" data-font="georgia"', response.text)
        with app.app_context():
            self.assertEqual(Settings.get('site_theme'), 'neon')
            self.assertEqual(Settings.get('site_font'), 'georgia')
            self.assertEqual(Settings.get('custom_background_css'), 'body { background: red; }')
        visitor_home = visitor.get('/').text
        self.assertIn('data-palette="neon" data-font="georgia"', visitor_home)
        self.assertNotIn('background: red', visitor_home)
        event = visitor.get('/api/session').json['event']
        self.assertEqual((event['theme'], event['font']), ('neon', 'georgia'))
        self.assertNotIn('background_css', event)

        for palette, font in [('forest', 'inter'), ('navy', 'unsupported')]:
            self.client.post('/admin/settings/appearance', data={
                'csrf_token': token, 'site_theme': palette, 'site_font': font,
            })
            event = visitor.get('/api/session').json['event']
            self.assertEqual((event['theme'], event['font']), ('neon', 'georgia'))

        with TemporaryDirectory(dir='uploads') as folder:
            old_folder = app.config['LOGO_UPLOAD_FOLDER']
            app.config['LOGO_UPLOAD_FOLDER'] = folder
            try:
                response = self.client.post('/admin/settings/event-config', data={
                    'csrf_token': token,
                    'ctf_name': 'Local event', 'scoreboard_visible': 'on',
                    'ctf_logo': (BytesIO(_png()), 'logo.png'),
                }, content_type='multipart/form-data', follow_redirects=True)
                self.assertEqual(response.status_code, 200)
                with app.app_context():
                    filename = Settings.get('ctf_logo')
                self.assertTrue(filename)
                self.assertTrue(self.client.get('/uploads/' + filename).data[1:4] == b'PNG')
            finally:
                app.config['LOGO_UPLOAD_FOLDER'] = old_folder

    def test_player_cannot_change_appearance(self):
        self.login()
        response = self.client.post('/admin/settings/appearance', data={
            'csrf_token': self.token('/profile'),
            'site_theme': 'neon',
            'site_font': 'georgia',
        })
        self.assertEqual(response.status_code, 302)
        event = self.client.get('/api/session').json['event']
        self.assertEqual((event['theme'], event['font']), ('navy', 'inter'))
        self.assertNotIn('adminThemeSelect', self.client.get('/').text)



if __name__ == '__main__':
    unittest.main()


class SubmissionChallengeTypeUI(unittest.TestCase):
    setUp = UIFlows.setUp
    token = UIFlows.token
    login = UIFlows.login
    def test_submission_challenge_type_filters_export_and_pagination(self):
        from models import db
        from models.challenge import Challenge
        from models.submission import Submission
        with app.app_context():
            db.session.get(Challenge, 1).is_dynamic = True
            dynamic = Challenge(name='Dynamic example', description='test', category='Web', flag='test', is_dynamic=False, docker_enabled=True)
            db.session.add(dynamic)
            db.session.flush()
            for i in range(52):
                db.session.add(Submission(user_id=2, challenge_id=1, submitted_flag='test', is_correct=False))
            db.session.add(Submission(user_id=1, challenge_id=dynamic.id, submitted_flag='dynamic', is_correct=True))
            db.session.commit()
        self.login(admin=True)
        page = self.client.get('/admin/submissions?page=2&challenge_type=static')
        self.assertEqual(page.status_code, 200)
        self.assertIn('Static</button>', page.text)
        self.assertNotIn('Dynamic</button>', page.text)
        filtered = self.client.get('/admin/submissions?challenge_type=dynamic')
        self.assertIn('Dynamic</button>', filtered.text)
        export = self.client.get('/admin/submissions/export?challenge_type=dynamic&user_id=2')
        self.assertEqual(len(export.text.strip().splitlines()), 1)
        export = self.client.get('/admin/submissions/export?challenge_type=dynamic&user_id=1')
        self.assertIn('Challenge Type', export.text)
        self.assertIn('Dynamic', export.text)
        self.assertEqual(len(export.text.strip().splitlines()), 2)
        self.client.post('/logout', headers={'X-CSRF-Token': self.client.get('/api/session').json['csrf_token']})
        self.login()
        self.assertEqual(self.client.get('/admin/submissions').status_code, 302)
