import re
import unittest

from tests.ui_fixture import app, seed


class AdminCSRFTests(unittest.TestCase):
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

    def test_toggle_challenge_requires_csrf_token(self):
        self.login(admin=True)
        path = '/admin/labs/1/toggle-enabled'
        token = self.token('/admin/labs')

        response = self.client.post(path)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.mimetype, 'text/html')

        requests = (
            ('form', {'data': {'csrf_token': token}}),
            ('header', {'headers': {'X-CSRF-Token': token}}),
        )
        for source, options in requests:
            with self.subTest(source=source):
                response = self.client.post(path, **options)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json['success'])

    def test_csrf_error_format(self):
        self.login(admin=True)
        self.token('/admin/labs')
        path = '/admin/labs/1/toggle-enabled'
        requests = (
            {'json': {}},
            {'headers': {'X-Requested-With': 'XMLHttpRequest'}},
            {'headers': {'Accept': 'text/html;q=0.5, application/json'}, 'data': {'csrf_token': 'wrong'}},
            {'headers': {'Accept': 'application/json'}, 'data': {'csrf_token': '\u2603'}},
        )
        for options in requests:
            with self.subTest(options=options):
                response = self.client.post(path, **options)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json, {'success': False, 'message': 'CSRF token invalid'})

        response = self.client.post(path, headers={'Accept': 'text/html, application/json;q=0.5'})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.mimetype, 'text/html')

    def test_mutating_routes_reject_missing_csrf_token(self):
        self.login(admin=True)
        self.token('/admin/labs')
        for rule in app.url_map.iter_rules():
            if not (
                rule.rule.startswith(('/admin/', '/hints/admin/'))
                or rule.endpoint == 'notifications.delete_notification'
            ):
                continue
            path = re.sub(r'<(?:(\w+):)?\w+>', lambda match: '1' if match[1] == 'int' else 'x', rule.rule)
            for method in sorted(rule.methods & {'POST', 'PUT', 'DELETE'}):
                with self.subTest(method=method, path=path):
                    response = self.client.open(path, method=method)
                    self.assertEqual(response.status_code, 403)
