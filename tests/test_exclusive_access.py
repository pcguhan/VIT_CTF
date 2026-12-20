import io
import unittest
import zipfile
from unittest.mock import patch

from openpyxl import Workbook

from models.access_allowlist import AccessAllowlistEntry
from routes.auth import oauth
from services import exclusive_access
from services.exclusive_access import BLOCKED_MESSAGE, AllowlistError, parse_allowlist
from tests.ui_fixture import app, seed


def xlsx(*rows):
    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    workbook.create_sheet('Second').append(['late@vitstudent.ac.in'])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


class ParseTests(unittest.TestCase):
    def test_reads_every_cell_and_sheet(self):
        data = xlsx(['Name', 'Email'], ['A', 'Alice.B2024@VITSTUDENT.ac.in'],
                    ['B', 'bob <bob.c2024@vitstudent.ac.in>; x@gmail.com'], [42, None])
        emails, skipped = parse_allowlist('list.xlsx', data)
        self.assertEqual(emails, ['alice.b2024@vitstudent.ac.in', 'bob.c2024@vitstudent.ac.in',
                                  'late@vitstudent.ac.in'])
        self.assertEqual(skipped, ['x@gmail.com'])

    def test_csv(self):
        emails, _ = parse_allowlist('list.csv', b'\xef\xbb\xbfemail\none@vitstudent.ac.in\n')
        self.assertEqual(emails, ['one@vitstudent.ac.in'])

    def test_rejects_bad_files(self):
        bomb = io.BytesIO()
        with zipfile.ZipFile(bomb, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('xl/worksheets/sheet1.xml', b'0' * (60 * 1024 ** 2))
        for name, data in (('list.xls', b'x'), ('list.xlsx', b'not a zip'),
                           ('list.xlsx', bomb.getvalue()), ('list.csv', b'x' * (6 * 1024 ** 2))):
            with self.subTest(name=name, size=len(data)):
                with self.assertRaises(AllowlistError):
                    parse_allowlist(name, data)


class ExclusiveAccessTests(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()

    def login(self, user):
        with self.client.session_transaction() as session:
            session['_user_id'] = user
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True

    def admin_post(self, **data):
        self.login('1:fixture-admin')
        token = self.client.get('/api/session').json['csrf_token']
        return self.client.post('/admin/exclusive-access', data={'csrf_token': token, **data},
                                content_type='multipart/form-data')

    def test_blocks_unlisted_players_everywhere_until_turned_off(self):
        self.assertEqual(self.admin_post(action='enable').status_code, 302)
        self.login('2:fixture-player')
        session = self.client.get('/api/session?messages=1').json
        self.assertIsNone(session['user'])
        self.assertIn(['error', BLOCKED_MESSAGE], session['messages'])
        api = self.client.get('/labs/api/catalog', headers={'Accept': 'application/json'})
        self.assertEqual(api.status_code, 403)
        self.assertEqual(api.json['message'], BLOCKED_MESSAGE)
        self.assertEqual(self.client.get('/profile/settings').status_code, 302)

        # Admins are never locked out.
        self.login('1:fixture-admin')
        self.assertTrue(self.client.get('/api/session').json['user']['is_admin'])

        self.admin_post(action='disable')
        self.login('2:fixture-player')
        self.assertIsNotNone(self.client.get('/api/session').json['user'])

    def test_listed_players_get_in(self):
        upload = xlsx(['player@vitstudent.ac.in'])
        response = self.admin_post(action='upload', allowlist_file=(io.BytesIO(upload), 'list.xlsx'))
        self.assertEqual(response.status_code, 302)
        self.admin_post(action='enable')
        self.login('2:fixture-player')
        self.assertIsNotNone(self.client.get('/api/session').json['user'])

        page = self.admin_post(action='upload', allowlist_file=(io.BytesIO(xlsx(['new@vitstudent.ac.in'])), 'l.xlsx'),
                               keep_existing='on')
        self.assertEqual(page.status_code, 302)
        with app.app_context():
            self.assertEqual(AccessAllowlistEntry.query.count(), 3)  # player, new, late
        self.admin_post(action='clear')
        with app.app_context():
            self.assertEqual(AccessAllowlistEntry.query.count(), 0)

    def test_google_sign_in_refused_when_not_listed(self):
        app.config.update(GOOGLE_CLIENT_ID='fixture', GOOGLE_CLIENT_SECRET='fixture',
                          GOOGLE_REDIRECT_URI='http://localhost/auth/google/callback')
        self.addCleanup(app.config.update, GOOGLE_CLIENT_ID='', GOOGLE_CLIENT_SECRET='', GOOGLE_REDIRECT_URI='')
        with app.app_context():
            exclusive_access.set_enabled(True)
            client = oauth.create_client('google')
        claims = dict(sub='google-9', email='outsider@vitstudent.ac.in', hd='vitstudent.ac.in',
                      email_verified=True, name='Outsider 24BCE0001')
        with patch.object(client, 'authorize_access_token', return_value={'userinfo': claims}):
            response = self.client.get('/auth/google/callback')
        self.assertTrue(response.location.endswith('/login'))
        session = self.client.get('/api/session?messages=1').json
        self.assertIsNone(session['user'])
        self.assertIn(['error', BLOCKED_MESSAGE], session['messages'])

    def test_only_admins_manage_it(self):
        self.login('2:fixture-player')
        token = self.client.get('/api/session').json['csrf_token']
        response = self.client.post('/admin/exclusive-access', data={'csrf_token': token, 'action': 'enable'})
        self.assertNotEqual(response.status_code, 302 if response.location and 'ctf' in response.location else 200)
        with app.app_context():
            self.assertFalse(exclusive_access.is_enabled())
        self.login('1:fixture-admin')
        self.assertIn(b'Exclusive Access', self.client.get('/admin/ctf-control').data)


if __name__ == '__main__':
    unittest.main()
