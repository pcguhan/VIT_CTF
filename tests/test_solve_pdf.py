import io
import unittest

from tests.ui_fixture import app, seed, register_test_session
from models import db
from models.user import User


class SolvePDFTests(unittest.TestCase):
    def setUp(self):
        seed()
        self.admin = self.login('1:fixture-admin')
        self.player = self.login('2:fixture-player')
        self.form = dict(name='Example', category='Web', flag='VIT{example}',
                         is_visible='true', difficulty='easy',
                         csrf_token=self.admin.get('/api/session').json['csrf_token'])

    def login(self, identity):
        client = app.test_client()
        with client.session_transaction() as session:
            session['_user_id'] = identity
            session['_fresh'] = True
            register_test_session(session)
        return client

    def test_admin_preview_requires_correct_test_and_does_not_score(self):
        from models.submission import Solve
        pdf = b'%PDF-1.4\nexample\n%%EOF'
        self.admin.post('/admin/challenges/create', data={
            **self.form, 'solve_pdf': (io.BytesIO(pdf), 'example.pdf')})
        url = '/challenges/2/solution.pdf'
        for flag, correct in [('wrong', False), ('VIT{example}', True)]:
            response = self.admin.post('/challenges/2/submit', data={
                'csrf_token': self.form['csrf_token'], 'flag': flag})
            self.assertTrue(response.json['test'])
            self.assertEqual(response.json['success'], correct)
            detail = self.admin.get('/challenges/2/api').json['challenge']
            self.assertFalse(detail['solved'])
            self.assertEqual(detail.get('solution_url'), url if correct else None)
            self.assertEqual(self.admin.get(url).status_code, 200 if correct else 404)
        self.assertEqual(self.admin.get(url + '?download=1').data, pdf)
        self.assertEqual(self.player.get(url).status_code, 404)
        self.assertEqual(self.login('1:fixture-admin').get(url).status_code, 404)
        with app.app_context():
            self.assertEqual(Solve.query.count(), 0)

    def test_private_attachment(self):
        pdf = b'%PDF-1.4\nexample\n%%EOF'
        created = self.admin.post('/admin/challenges/create', data={
            **self.form, 'solve_pdf': (io.BytesIO(pdf), 'example.pdf')})
        self.assertEqual(created.status_code, 302)
        url = '/challenges/2/solution.pdf'
        self.assertNotEqual(app.test_client().get(url).status_code, 200)
        detail = self.player.get('/challenges/2/api').json
        self.assertNotIn('solution_url', detail['challenge'])
        self.assertEqual(detail['files'], [])
        token = self.player.get('/api/session').json['csrf_token']
        for flag, correct in [('wrong', False), ('VIT{example}', True)]:
            result = self.player.post('/challenges/2/submit', data={'csrf_token': token, 'flag': flag})
            self.assertEqual(result.json['success'], correct, result.text)
            self.assertEqual(self.player.get(url).status_code, 200 if correct else 404)
        self.assertEqual(self.player.get('/challenges/2/api').json['challenge']['solution_url'], url)
        for suffix, disposition in [('', 'inline'), ('?download=1', 'attachment')]:
            response = self.player.get(url + suffix)
            self.assertEqual(response.data, pdf)
            self.assertTrue(response.headers['Content-Disposition'].startswith(disposition))
            self.assertIn('no-store', response.headers['Cache-Control'])
        with app.app_context():
            db.session.add(User(username='other', email='other@vitstudent.ac.in', google_sub='other'))
            db.session.commit()
        self.assertEqual(self.login('3:other').get(url + '?download=1').status_code, 404)
        edit = '/admin/challenges/2/edit'
        self.assertIn('Remove current PDF', self.admin.get(edit).text)
        self.admin.post(edit, data={**self.form, 'solve_pdf': (io.BytesIO(b'bad'), 'bad.pdf')})
        self.assertEqual(self.player.get(url).data, pdf)
        self.admin.post(edit, data={**self.form, 'remove_solve_pdf': '1'})
        self.assertEqual(self.player.get(url).status_code, 404)
