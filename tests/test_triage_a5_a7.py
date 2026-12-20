import re
import unittest
from unittest.mock import patch

from tests.ui_fixture import app, seed
from models import db
from models.challenge import Challenge
from models.settings import Settings
from models.submission import Solve
from models.user import User
from services.scoring import ScoringService


class SubmissionAndScoringTriage(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()

    def token(self, path='/login'):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        return re.search(r'name="csrf-token" content="([^"]+)"', response.text).group(1)

    def login(self):
        with self.client.session_transaction() as session:
            session['_user_id'] = '2:fixture-player'
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True

    def seed_dynamic_solves(self, solve_count):
        with app.app_context():
            challenge = db.session.get(Challenge, 1)
            challenge.is_dynamic = True
            challenge.initial_points = 500
            challenge.minimum_points = 100
            challenge.decay_solves = 10
            solvers = [User.query.filter_by(google_sub='fixture-player').one()]
            for number in range(2, solve_count + 1):
                username = f'triage-solver-{number}'
                solvers.append(User(username=username, email=f'{username}@vitstudent.ac.in',
                                    google_sub=username))
            db.session.add_all(solvers)
            db.session.flush()
            solver_ids = [user.id for user in solvers]
            db.session.add_all([
                Solve(user_id=user_id, challenge_id=challenge.id, points_earned=500,
                      is_first_blood=index == 0)
                for index, user_id in enumerate(solver_ids)
            ])
            db.session.commit()
            Settings.set('first_blood_bonus', 0, 'int')
        return solver_ids

    def catalog_points(self):
        response = self.client.get('/labs/api/catalog')
        self.assertEqual(response.status_code, 200, response.text)
        return next(challenge['points'] for challenge in response.json['challenges']
                    if challenge['id'] == 1)

    def scoreboard_scores(self, solver_ids):
        response = self.client.get('/scoreboard/api/view')
        self.assertEqual(response.status_code, 200, response.text)
        return {row['id']: row['score'] for row in response.json['rows']
                if row['id'] in solver_ids}

    def test_two_wrong_submissions_both_return_incorrect_flag(self):
        self.login()
        headers = {'X-CSRF-Token': self.token('/labs/1')}
        for flag in ('incorrect', 'still incorrect'):
            with self.subTest(flag=flag):
                response = self.client.post('/labs/1/submit', data={'flag': flag},
                                            headers=headers)
                self.assertEqual(response.status_code, 400, response.json)
                self.assertEqual(response.json['message'], 'Incorrect flag')

    def test_first_solve_preserves_initial_points_in_catalog_and_scoreboard(self):
        solver_ids = self.seed_dynamic_solves(1)
        self.login()

        points = self.catalog_points()
        self.assertEqual(points, 500)
        self.assertEqual(self.scoreboard_scores(solver_ids), dict.fromkeys(solver_ids, points))

    def test_three_solves_use_same_decayed_points_in_catalog_and_scoreboard(self):
        solver_ids = self.seed_dynamic_solves(3)
        with app.app_context():
            Settings.set('decay_function', 'logarithmic')
            challenge = db.session.get(Challenge, 1)
            expected = ScoringService.calculate_dynamic_points(challenge)
        self.login()

        points = self.catalog_points()
        self.assertEqual(points, expected)
        self.assertEqual(self.scoreboard_scores(solver_ids), dict.fromkeys(solver_ids, points))

    def test_missing_decay_setting_uses_configured_parabolic_decay(self):
        solver_ids = self.seed_dynamic_solves(3)
        self.login()

        with patch.dict(app.config, DECAY_FUNCTION='parabolic'):
            with app.app_context():
                self.assertIsNone(Settings.query.filter_by(key='decay_function').first())
                challenge = db.session.get(Challenge, 1)
                parabolic = ScoringService.calculate_dynamic_points(challenge, decay_function='parabolic')
                logarithmic = ScoringService.calculate_dynamic_points(challenge, decay_function='logarithmic')
                configured = ScoringService.calculate_dynamic_points(challenge)
            self.assertNotEqual(parabolic, logarithmic)
            self.assertEqual(configured, parabolic)
            self.assertEqual(self.catalog_points(), parabolic)
            self.assertEqual(self.scoreboard_scores(solver_ids), dict.fromkeys(solver_ids, parabolic))
