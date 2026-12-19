import unittest
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from flask import redirect

from tests.ui_fixture import app, seed
from models import db
from models.challenge import Challenge
from models.file import ChallengeFile
from models.notification import Notification
from routes.auth import oauth


MUTATING_METHODS = {'POST', 'PUT', 'DELETE'}
REDIRECT_CODES = {301, 302, 303, 307, 308}
JSON_HEADERS = {'Accept': 'application/json'}


class AuthAndSecurityTriage(unittest.TestCase):
    def setUp(self):
        seed()
        self.enterContext(patch('docker.from_env'))
        self.enterContext(patch('docker.DockerClient'))
        self.player = self.signed_in_client('2:fixture-player')
        self.admin = self.signed_in_client('1:fixture-admin')

    def signed_in_client(self, identity):
        client = app.test_client()
        with client.session_transaction() as session:
            session['_user_id'] = identity
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True
            session['_csrf_token'] = 'triage-t1-token'
        return client

    def csrf_headers(self, client):
        token = client.get('/api/session').json['csrf_token']
        return {**JSON_HEADERS, 'X-CSRF-Token': token}

    def rule_path(self, rule):
        defaults = rule.defaults or {}
        values = {name: 2 if name == 'user_id' else 1 for name in rule.arguments - defaults.keys()}
        _, path = rule.build(values, append_unknown=False)
        return path

    def test_participant_sign_in_always_opens_guide(self):
        protected = '/challenges/1?tab=hints&sort=cost'
        anonymous = app.test_client()
        response = anonymous.get(protected)
        parsed = urlsplit(response.location)
        self.assertEqual(parsed.path, '/login')
        self.assertEqual(parse_qs(parsed.query), {'next': [protected]})

        config = dict(GOOGLE_CLIENT_ID='fixture', GOOGLE_CLIENT_SECRET='fixture',
                      GOOGLE_REDIRECT_URI='http://localhost/auth/google/callback')
        claims = dict(sub='fixture-player', email='player@vitstudent.ac.in',
                      hd='vitstudent.ac.in', email_verified=True, name='Preview Player')
        with app.app_context():
            google = oauth.create_client('google')
        with patch.dict(app.config, config), \
                patch.object(google, 'authorize_redirect', return_value=redirect('/mock-google')), \
                patch.object(google, 'authorize_access_token', return_value={'userinfo': claims}):
            for next_page in (protected, '/profile', '//evil.com', 'https://evil.com/'):
                with self.subTest(next_page=next_page):
                    client = app.test_client()
                    start = client.get('/auth/google', query_string={'next': next_page})
                    self.assertEqual(start.location, '/mock-google')
                    callback = client.get('/auth/google/callback')
                    self.assertEqual(callback.location, '/guide')
                    self.assertEqual(client.get('/api/session').json['user']['id'], 2)

    def test_existing_session_is_rejected_immediately_after_deactivation(self):
        self.assertEqual(self.player.get('/profile').status_code, 200)
        response = self.admin.post('/admin/users/2/toggle-active', headers=self.csrf_headers(self.admin))
        self.assertEqual(response.status_code, 200)
        self.assertIs(response.json['is_active'], False)
        response = self.player.get('/api/profile', headers=JSON_HEADERS)
        self.assertEqual(response.status_code, 401)
        self.assertIsNone(self.player.get('/api/session').json['user'])

    def test_logout_clears_session_and_protected_responses_are_not_stored(self):
        for client, paths in (
            (self.player, ('/challenges/1', '/profile', '/api/profile')),
            (self.admin, ('/admin/', '/admin/users/2/solves')),
        ):
            for path in paths:
                with self.subTest(path=path):
                    response = client.get(path)
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.cache_control.no_store)

            headers = self.csrf_headers(client)
            response = client.post('/logout', headers=headers)
            self.assertIn(response.status_code, REDIRECT_CODES)
            with client.session_transaction() as session:
                self.assertNotIn('_user_id', session)
                self.assertNotIn('_csrf_token', session)
            self.assertIsNone(client.get('/api/session').json['user'])
            for path in paths:
                with self.subTest(path=path):
                    response = client.get(path)
                    self.assertIn(response.status_code, REDIRECT_CODES)
                    self.assertEqual(urlsplit(response.location).path, '/login')

    def test_every_admin_url_denies_player_with_valid_csrf(self):
        headers = self.csrf_headers(self.player)
        for rule in app.url_map.iter_rules():
            if not rule.rule.startswith('/admin/'):
                continue
            path = self.rule_path(rule)
            for method in sorted(rule.methods & (MUTATING_METHODS | {'GET'})):
                with self.subTest(method=method, path=path):
                    response = self.player.open(path, method=method, headers=headers)
                    self.assertIn(response.status_code, REDIRECT_CODES | {403})

    def test_session_returns_only_the_signed_in_identity(self):
        for client, expected_id, email, other_id, other_email in (
            (self.player, 2, 'player@vitstudent.ac.in', 1, 'admin@vitstudent.ac.in'),
            (self.admin, 1, 'admin@vitstudent.ac.in', 2, 'player@vitstudent.ac.in'),
        ):
            with self.subTest(user_id=expected_id):
                response = client.get('/api/session', query_string={'user_id': other_id})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json['user']['id'], expected_id)
                self.assertEqual(response.json['user']['email'], email)
                self.assertNotIn(other_email, response.text)
                self.assertTrue(response.cache_control.no_store)
        anonymous = app.test_client().get('/api/session', query_string={'user_id': 1})
        self.assertIsNone(anonymous.json['user'])
        self.assertNotIn('admin@vitstudent.ac.in', anonymous.text)

    def test_every_mutating_route_rejects_missing_csrf(self):
        allowed = REDIRECT_CODES | {400, 401, 403, 404}
        for rule in app.url_map.iter_rules():
            methods = rule.methods & MUTATING_METHODS
            if not methods:
                continue
            path = self.rule_path(rule)
            for method in sorted(methods):
                for role, client in (('player', self.player), ('admin', self.admin)):
                    with self.subTest(method=method, path=path, role=role):
                        response = client.open(path, method=method, headers=JSON_HEADERS, json={})
                        self.assertIn(response.status_code, allowed)

    def test_challenge_descriptions_and_notifications_are_escaped_in_jinja(self):
        description = '<b>Challenge description fixture</b>'
        body = '<strong>Notification body fixture</strong>'
        with app.app_context():
            db.session.get(Challenge, 1).description = description
            db.session.add(Notification(title='Triage fixture', body=body, sent_by=1))
            db.session.commit()

        for client in (self.player, self.admin):
            response = client.get('/challenges/1')
            self.assertEqual(response.status_code, 200)
            self.assertIn(escape(description), response.text)
            self.assertNotIn(description, response.text)
            self.assertEqual(client.get('/challenges/1/api').json['challenge']['description'], description)
            self.assertEqual(client.get('/api/notifications').json['notifications'][0]['body'], body)
        response = self.admin.get('/admin/notifications')
        self.assertEqual(response.status_code, 200)
        self.assertIn(escape(body), response.text)
        self.assertNotIn(body, response.text)

    def test_scoreboard_stats_requires_sign_in(self):
        path = '/scoreboard/api/stats'
        anonymous = app.test_client()
        response = anonymous.get(path, headers=JSON_HEADERS)
        self.assertEqual(response.status_code, 401)
        self.assertNotIn('total_users', response.json)
        self.assertEqual(urlsplit(anonymous.get(path).location).path, '/login')
        for client in (self.player, self.admin):
            response = client.get(path, headers=JSON_HEADERS)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json['total_users'], 2)
            self.assertIn('total_submissions', response.json)

    def test_html_and_svg_challenge_downloads_are_attachments(self):
        files = (
            ('fixture.html', 'text/html', '<p>HTML fixture</p>'),
            ('fixture.svg', 'image/svg+xml', '<svg xmlns="http://www.w3.org/2000/svg"/>'),
        )
        with TemporaryDirectory(dir=app.root_path) as folder, patch.dict(app.config, {'UPLOAD_FOLDER': folder}):
            with app.app_context():
                for filename, mimetype, content in files:
                    path = Path(folder) / filename
                    path.write_text(content, encoding='utf-8')
                    db.session.add(ChallengeFile(challenge_id=1, original_filename=filename,
                                                 stored_filename=filename, filepath=str(path),
                                                 relative_path=filename, mime_type=mimetype))
                db.session.commit()
            for client in (self.player, self.admin):
                for filename, mimetype, content in files:
                    with self.subTest(filename=filename), client.get(f'/files/{filename}') as response:
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.headers['Content-Disposition'], f'attachment; filename={filename}')
                        self.assertEqual(response.mimetype, mimetype)
                        self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
                        self.assertEqual(response.text, content)
