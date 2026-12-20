from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.ui_fixture import app, seed
from models import db
from models.audit_log import AuditLog
from models.branching import ChallengeFlag
from models.challenge import Challenge
from models.hint import Hint
from models.settings import Settings
from models.submission import Solve


class ChallengeAndAdminCorrectness(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()
        self.headers = {'X-CSRF-Token': 'triage-test-token'}
        self.login(admin=True)

    def login(self, *, admin):
        with self.client.session_transaction() as session:
            session['_user_id'] = '1:fixture-admin' if admin else '2:fixture-player'
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True
            session['_csrf_token'] = self.headers['X-CSRF-Token']

    def post(self, path, **kwargs):
        return self.client.post(path, headers=self.headers, **kwargs)

    def test_per_participant_docker_flags_ignore_static_input(self):
        response = self.post('/admin/labs/create', data={
            'name': 'Docker challenge',
            'category': 'Web',
            'description': 'Find the injected flag.',
            'docker_enabled': 'true',
            'flag_type': 'per_participant',
            'flag_prefix': 'CUSTOM',
            'flag': 'flag{test}',
            'additional_flags[]': 'flag{extra}',
            'is_regex': 'true',
            'is_visible': 'true',
        })
        self.assertEqual(response.status_code, 302)
        with app.app_context():
            challenge = Challenge.query.filter_by(name='Docker challenge').one()
            challenge_id, seed_flag = challenge.id, challenge.flag
            self.assertRegex(seed_flag, r'^CUSTOM\{[0-9a-f]{48}\}$')
            self.assertEqual(ChallengeFlag.query.filter_by(challenge_id=challenge_id).count(), 0)

        page = self.client.get(f'/admin/labs/{challenge_id}/edit')
        self.assertEqual(page.status_code, 200)
        self.assertIn('value="CUSTOM"', page.text)
        self.assertNotIn(seed_flag, page.text)

        self.login(admin=False)
        for flag in ('flag{test}', 'flag{extra}', seed_flag):
            with self.subTest(flag=flag):
                response = self.post(f'/labs/{challenge_id}/submit', data={'flag': flag})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json['message'], 'Incorrect flag')

    def test_solve_message_mentions_no_unlocks(self):
        self.login(admin=False)
        response = self.post('/labs/1/submit', data={'flag': 'VIT{local_preview}'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['message'], 'Correct flag! Challenge solved!')
        self.assertNotIn('unlocked_challenges', response.json)

    def test_challenge_description_can_be_omitted_and_cleared(self):
        response = self.post('/admin/labs/create', data={
            'name': 'No description', 'category': 'Web', 'flag': 'flag{test}',
        })
        self.assertEqual(response.status_code, 302)
        with app.app_context():
            challenge = Challenge.query.filter_by(name='No description').one()
            self.assertEqual(challenge.description, '')
            challenge_id = challenge.id
            challenge.description = 'Existing description'
            db.session.commit()
        response = self.post(f'/admin/labs/{challenge_id}/edit', data={
            'name': 'No description', 'category': 'Web', 'flag': 'flag{test}',
        })
        self.assertEqual(response.status_code, 302)
        with app.app_context():
            self.assertEqual(db.session.get(Challenge, challenge_id).description, '')

    def test_points_adjustment_requires_integer_and_records_reason(self):
        path = '/admin/users/2/adjust-points'
        for points in (1.5, 'invalid', None, True):
            with self.subTest(points=points):
                self.assertEqual(self.post(path, json={'points': points}).status_code, 400)
        response = self.post(path, json={'points': -25, 'reason': 'Correct duplicate award'})
        self.assertEqual(response.status_code, 200)
        with app.app_context():
            adjustment = Solve.query.one()
            self.assertEqual(adjustment.points_earned, -25)
            audit = AuditLog.query.filter_by(action='ADJUST_POINTS').one()
            self.assertEqual(audit.user_id, 1)
            self.assertEqual(audit.details, {
                'target_user_id': 2, 'points': -25, 'reason': 'Correct duplicate award',
            })

    def test_settings_page_rejects_post(self):
        self.assertEqual(self.post('/admin/settings').status_code, 405)

    def test_event_description_can_be_cleared_and_name_cannot(self):
        path = '/admin/settings/event-config'
        self.assertEqual(self.post(path, data={'ctf_name': 'Updated event', 'ctf_description': ''}).status_code, 302)
        self.assertEqual(self.post(path, data={'ctf_name': ' ', 'ctf_description': 'New text'}).status_code, 302)
        with app.app_context():
            self.assertEqual(Settings.get('ctf_name'), 'Updated event')
            self.assertEqual(Settings.get('ctf_description'), '')

    def test_ctf_schedule_rejects_end_at_or_before_start(self):
        with app.app_context():
            start = datetime(2026, 12, 1, 10)
            end = datetime(2026, 12, 1, 12)
            Settings.set('ctf_start_time', start, 'datetime')
            Settings.set('ctf_end_time', end, 'datetime')

        for times in (
            {'start_time': '2026-12-01T13:00', 'end_time': '2026-12-01T12:00'},
            {'end_time': '2026-12-01T10:00'},
        ):
            with self.subTest(times=times):
                response = self.post('/admin/ctf-control', data={'action': 'set_times', **times})
                self.assertEqual(response.status_code, 302)
                with app.app_context():
                    self.assertEqual(Settings.get('ctf_start_time'), start)
                    self.assertEqual(Settings.get('ctf_end_time'), end)

    def test_backups_validate_names_and_sanitize_uploads(self):
        base = '/admin/backups/api'
        with TemporaryDirectory(dir='.') as folder:
            with patch('routes.admin.backup_paths.backup_dir', return_value=Path(folder)) as backup_dir:
                for action in ('delete', 'restore'):
                    response = self.post(f'{base}/{action}', json={'backup_name': 'backup_invalid.name'})
                    self.assertEqual(response.json['error'], 'Invalid backup name')
                response = self.client.get(f'{base}/download/backup_invalid.name')
                self.assertEqual(response.status_code, 302)
                response = self.post(f'{base}/upload', data={
                    'backup_file': (BytesIO(b'dump'), 'backup_invalid.name.sql.gz'),
                })
                self.assertEqual(response.json['error'], 'Invalid backup name')
                backup_dir.assert_not_called()

                response = self.post(f'{base}/upload', data={
                    'backup_file': (BytesIO(b'dump'), 'backup_valid name.sql.gz'),
                })
                self.assertTrue(response.json['success'])
                self.assertEqual(response.json['backup']['backup_name'], 'backup_valid_name')
                self.assertEqual((Path(folder) / 'backup_valid_name.sql.gz').read_bytes(), b'dump')

    def test_event_logo_rejects_disallowed_extension(self):
        with patch('routes.admin.os.makedirs') as make_directory:
            response = self.post('/admin/settings/event-config', data={
                'ctf_name': 'Updated event',
                'ctf_logo': (BytesIO(b'<svg/>'), 'logo.svg'),
            })
        self.assertEqual(response.status_code, 302)
        make_directory.assert_not_called()
        with app.app_context():
            self.assertIsNone(Settings.get('ctf_logo'))

    def test_invalid_challenge_numbers_rerender_without_saving(self):
        for path, values, error in (
            ('/admin/labs/create', {'initial_points': ''}, 'Initial points must be an integer'),
            ('/admin/labs/create', {
                'hint_content[]': 'New hint', 'hint_order[]': 'bad',
            }, 'Hint order must be an integer'),
            ('/admin/labs/1/edit', {
                'existing_hint_content_1': 'Edited hint', 'existing_hint_cost_1': 'bad',
            }, 'Existing hint cost 1 must be an integer'),
        ):
            with self.subTest(path=path, values=values):
                response = self.post(path, data={
                    'name': 'Changed name', 'description': 'Description', 'category': 'Web',
                    'flag': 'flag{static}', **values,
                })
                self.assertEqual(response.status_code, 200)
                self.assertIn(error, response.text)
                with app.app_context():
                    self.assertEqual(Challenge.query.one().name, 'Inspect the request')
                    self.assertEqual(Hint.query.one().content, 'Inspect the response headers.')
