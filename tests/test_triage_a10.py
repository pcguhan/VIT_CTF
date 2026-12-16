import json
import re
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from tests.ui_fixture import app, seed
from models import db
from models.audit_log import AuditLog
from models.challenge import Challenge
from models.hint import HintUnlock
from models.settings import Settings
from models.submission import Solve, Submission
from models.user import User
from scripts.report_admin_activity import report_admin_activity
from services.cache import cache_service
from services.container_manager import container_orchestrator
from services.websocket import socketio


FLAG = 'VIT{local_preview}'


class AdminParticipationTests(unittest.TestCase):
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

    def test_admin_flag_submission_is_audited_without_participation(self):
        self.login(admin=True)
        headers = {'X-CSRF-Token': self.token('/profile')}
        with app.app_context():
            challenge = db.session.get(Challenge, 1)
            challenge.docker_enabled = True
            challenge.is_visible = False
            challenge.is_enabled = False
            Settings.set('ctf_paused', True, 'bool')
            db.session.commit()

        with patch.object(container_orchestrator, 'stop_container') as stop, patch.object(socketio, 'emit') as emit:
            for flag, correct, status, message in (
                (FLAG, True, 200, 'Correct flag (admin test, not scored)'),
                ('incorrect', False, 400, 'Incorrect flag (admin test)'),
            ):
                with self.subTest(correct=correct):
                    response = self.client.post('/challenges/1/submit', data={'flag': flag}, headers=headers)
                    self.assertEqual(response.status_code, status)
                    self.assertEqual(response.json, {'success': correct, 'message': message, 'test': True})
                    self.assertFalse(cache_service.redis_client.exists('solve_lock:1:1'))
            stop.assert_not_called()
            emit.assert_not_called()

        with app.app_context():
            self.assertEqual(Solve.query.count(), 0)
            self.assertEqual(Submission.query.count(), 0)
            events = AuditLog.query.filter_by(user_id=1).order_by(AuditLog.id).all()
            self.assertEqual([(event.action, event.details) for event in events], [
                ('ADMIN_TEST_FLAG', {'challenge_id': 1, 'is_correct': True}),
                ('ADMIN_TEST_FLAG', {'challenge_id': 1, 'is_correct': False}),
            ])

    def test_explore_endpoint_is_gone(self):
        self.login(admin=True)
        headers = {'X-CSRF-Token': self.token('/profile')}
        self.assertEqual(self.client.post('/challenges/1/explore', data={'flag': FLAG}, headers=headers).status_code, 404)

    def test_standings_use_current_admin_roles_and_require_a_google_identity(self):
        with app.app_context():
            db.session.add(User(username='unlinked', email='legacy@vitstudent.ac.in', admin_granted=True))
            db.session.commit()
        app.config['GOOGLE_ADMIN_EMAILS'] = frozenset({'admin@vitstudent.ac.in', 'legacy@vitstudent.ac.in'})
        self.login()

        def ranks():
            response = self.client.get('/scoreboard/api/view')
            self.assertEqual(response.status_code, 200)
            return [(row['id'], row['rank']) for row in response.json['rows']]

        self.assertEqual(ranks(), [(2, 1), (3, 2)])
        for emails, expected in (
            ({'admin@vitstudent.ac.in', 'legacy@vitstudent.ac.in', 'player@vitstudent.ac.in'}, [(3, 1)]),
            ({'admin@vitstudent.ac.in', 'legacy@vitstudent.ac.in'}, [(2, 1), (3, 2)]),
        ):
            app.config['GOOGLE_ADMIN_EMAILS'] = frozenset(emails)
            self.assertEqual(ranks(), expected)

    def test_first_participant_solve_earns_first_blood_after_a_legacy_admin_solve(self):
        with app.app_context():
            db.session.get(Challenge, 1).is_dynamic = True
            db.session.add(Solve(user_id=1, challenge_id=1, points_earned=125, is_first_blood=True))
            Settings.set('first_blood_bonus', 25, 'int')
            db.session.commit()

        self.login()
        response = self.client.post('/challenges/1/submit', data={'flag': FLAG},
                                    headers={'X-CSRF-Token': self.token('/challenges/1')})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json['first_blood'])
        self.assertEqual(response.json['points'], 125)
        rows = self.client.get('/scoreboard/api/view').json['rows']
        self.assertEqual([(row['id'], row['rank'], row['score'], row['first_bloods']) for row in rows], [(2, 1, 125, 1)])
        self.assertEqual(self.client.get('/api/profile').json['total_score'], 125)
        with app.app_context():
            self.assertTrue(Solve.query.filter_by(user_id=2, challenge_id=1).one().is_first_blood)
            self.assertTrue(Solve.query.filter_by(user_id=1, challenge_id=1).one().is_first_blood)
            self.assertEqual(db.session.get(Challenge, 1).get_solves_count(), 1)

    def test_admin_hint_unlock_is_refused(self):
        self.login(admin=True)
        response = self.client.post('/hints/1/unlock', headers={'X-CSRF-Token': self.token('/profile')})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json, {'success': False, 'message': 'Admins see every hint without unlocking it.'})
        with app.app_context():
            self.assertEqual(HintUnlock.query.count(), 0)

    def test_admin_points_adjustment_is_refused(self):
        self.login(admin=True)
        response = self.client.post('/admin/users/1/adjust-points', json={'points': 50},
                                    headers={'X-CSRF-Token': self.token('/admin/users')})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json, {'success': False, 'message': 'Admin accounts do not have a score.'})
        with app.app_context():
            self.assertEqual(Solve.query.count(), 0)

    def test_frozen_standings_remove_current_admins_and_close_rank_gaps(self):
        snapshot = json.dumps({'at': '2026-01-01T00:00:00Z', 'rows': [
            {'id': 1, 'name': 'preview-admin', 'score': 100, 'rank': 1},
            {'id': 3, 'name': 'promoted', 'score': 50, 'rank': 2},
            {'id': 2, 'name': 'preview-player', 'score': 25, 'rank': 3},
        ]})
        with app.app_context():
            promoted = User(id=3, username='promoted', email='promoted@vitstudent.ac.in', google_sub='promoted')
            db.session.add(promoted)
            Settings.set('scoreboard_snapshot', snapshot)
            app.config['GOOGLE_ADMIN_EMAILS'] = frozenset({'admin@vitstudent.ac.in', 'promoted@vitstudent.ac.in'})
            db.session.commit()

        self.login()
        response = self.client.get('/scoreboard/api/view')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['frozen_at'], '2026-01-01T00:00:00Z')
        self.assertEqual(response.json['rows'], [{
            'id': 2, 'name': 'Preview Player', 'score': 25, 'rank': 1,
            'public_name': 'Preview Player', 'reg_no': None, 'avatar_url': None,
        }])
        with app.app_context():
            self.assertEqual(Settings.get('scoreboard_snapshot'), snapshot)

    def test_admin_profile_hides_legacy_activity_and_report_counts_it(self):
        with app.app_context():
            db.session.add_all([
                Solve(user_id=1, challenge_id=1, points_earned=100),
                HintUnlock(user_id=1, hint_id=1, cost_paid=5),
                Submission(user_id=1, challenge_id=1, submitted_flag=FLAG, is_correct=True),
                User(username='new-admin', email='new@vitstudent.ac.in', google_sub='new-admin', admin_granted=True),
            ])
            db.session.commit()
            app.config['GOOGLE_ADMIN_EMAILS'] = frozenset({'admin@vitstudent.ac.in', 'new@vitstudent.ac.in'})
            with redirect_stdout(StringIO()) as output:
                report_admin_activity()
            self.assertEqual(output.getvalue().splitlines(), [
                '1 (preview-admin) solves=1 hint_unlocks=1 submissions=1',
                '3 (new-admin) solves=0 hint_unlocks=0 submissions=0',
            ])

        self.login(admin=True)
        response = self.client.get('/api/profile')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {
            'is_admin': True, 'total_score': 0, 'challenges_solved': 0, 'solves': [],
            'rank': None, 'total_points_available': 100, 'first_bloods': 0,
            'public_name': 'Preview Admin', 'reg_no': None, 'avatar_url': None,
        })
