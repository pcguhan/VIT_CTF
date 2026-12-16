from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import re
from threading import Event
import unittest
from unittest.mock import patch

from tests.ui_fixture import app, seed
from models import db
from models.branching import ChallengeFlag
from models.challenge import Challenge
from models.hint import Hint, HintUnlock
from models.settings import Settings
from models.submission import Solve, Submission
from models.user import User
from services.cache import cache_service
from services.container_manager import container_orchestrator


FLAG = 'VIT{local_preview}'


class SubmissionAndScoringChecks(unittest.TestCase):
    def setUp(self):
        seed()
        self.enterContext(patch('services.login_allowlist.read_entries', return_value={'*@vitstudent.ac.in'}))
        self.enterContext(patch.object(container_orchestrator, '_ensure_docker_client'))
        self.enterContext(patch.object(container_orchestrator, 'docker_client'))
        self.player = self.client_for('2:fixture-player')
        self.admin = self.client_for('1:fixture-admin')
        self.headers = {'X-CSRF-Token': 'triage-t2'}

    def client_for(self, user_id):
        client = app.test_client()
        with client.session_transaction() as session:
            session['_user_id'] = user_id
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True
            session['_csrf_token'] = 'triage-t2'
        return client

    def add_players(self, count):
        with app.app_context():
            users = [
                User(username=f't2-player-{i}', email=f't2-player-{i}@vitstudent.ac.in',
                     google_sub=f't2-player-{i}')
                for i in range(count)
            ]
            db.session.add_all(users)
            db.session.commit()
            identities = [(user.id, user.get_id()) for user in users]
        return [(user_id, self.client_for(identity)) for user_id, identity in identities]

    def add_challenge(self, name, **values):
        challenge = Challenge(name=name, description='Triage fixture', category='Web', **values)
        db.session.add(challenge)
        db.session.flush()
        return challenge.id

    def submit(self, flag=FLAG, *, client=None, challenge=1, action='submit'):
        return (client or self.player).post(
            f'/challenges/{challenge}/{action}', data={'flag': flag}, headers=self.headers,
        )

    def get_json(self, client, path):
        response = client.get(path)
        self.assertEqual(response.status_code, 200, path)
        return response.json

    def scoreboard(self, client=None):
        return self.get_json(client or self.player, '/scoreboard/api/view')['rows']

    def test_flag_matching(self):
        with app.app_context():
            insensitive = self.add_challenge('Case insensitive', flag='MiXeD', flag_case_sensitive=False)
            configured = self.add_challenge('Configured flags', flag='primary')
            db.session.add_all([
                ChallengeFlag(challenge_id=configured, flag_value='primary'),
                ChallengeFlag(challenge_id=configured, flag_value='alternate'),
                ChallengeFlag(challenge_id=configured, flag_value=r'code-[0-9]+', is_regex=True),
            ])
            db.session.commit()
        extra_players = self.add_players(2)
        cases = (
            (1, 'incorrect', self.player, False),
            (1, f' \t{FLAG}\n', self.player, True),
            (insensitive, 'mixed', self.player, True),
            (configured, 'prefix-code-42', self.player, False),
            (configured, 'code-42', self.player, True),
            (configured, 'primary', extra_players[0][1], True),
            (configured, 'alternate', extra_players[1][1], True),
        )
        for challenge, flag, client, correct in cases:
            with self.subTest(challenge=challenge, flag=flag):
                for actor in (self.admin, client):
                    response = self.submit(flag, client=actor, challenge=challenge)
                    self.assertEqual(response.status_code, 200 if correct else 400, response.json)
                    self.assertEqual(response.json['success'], correct)
                    if actor is self.admin:
                        self.assertTrue(response.json['test'])
                    elif not correct:
                        self.assertEqual(response.json['message'], 'Incorrect flag')
        with app.app_context():
            self.assertEqual(Solve.query.count(), 5)
            self.assertEqual(Submission.query.count(), 7)
            self.assertFalse(Solve.query.filter_by(user_id=1).count())
            self.assertFalse(Submission.query.filter_by(user_id=1).count())

    def test_max_attempts_reports_remaining_and_blocks_correct_flag(self):
        with app.app_context():
            db.session.get(Challenge, 1).max_attempts = 2
            db.session.commit()
        for remaining in (1, 0):
            response = self.submit('incorrect')
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json['attempts_remaining'], remaining)
        response = self.submit()
        self.assertEqual(response.status_code, 400)
        self.assertIn('Maximum attempts (2) reached', response.json['message'])
        self.assertTrue(self.submit(client=self.admin).json['test'])
        with app.app_context():
            self.assertEqual(Submission.query.count(), 2)
            self.assertEqual(Solve.query.count(), 0)

    def test_eleventh_attempt_is_rate_limited(self):
        for _ in range(10):
            response = self.submit('incorrect')
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json['message'], 'Incorrect flag')
        response = self.submit()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json['message'], 'Too many attempts. Please wait before trying again.')
        self.assertTrue(self.submit(client=self.admin).json['test'])
        with app.app_context():
            self.assertEqual(Submission.query.count(), 10)
            self.assertEqual(Solve.query.count(), 0)

    def test_five_parallel_submits_create_one_solve(self):
        clients = [self.client_for('2:fixture-player') for _ in range(5)]
        acquired = Event()
        release = Event()
        redis = cache_service.redis_client
        original_set = redis.set

        def pause_lock_holder(key, *args, **kwargs):
            result = original_set(key, *args, **kwargs)
            if key == 'solve_lock:1:2' and kwargs.get('nx') and result:
                acquired.set()
                if not release.wait(timeout=5):
                    raise TimeoutError('Other submissions did not reach the lock')
            return result

        # Keep the winning request at the Redis lock while the other requests
        # finish. The in-memory SQLite connection sees only one writer.
        with patch.object(redis, 'set', side_effect=pause_lock_holder):
            with ThreadPoolExecutor(max_workers=5) as pool:
                winner = pool.submit(self.submit, client=clients[0])
                try:
                    self.assertTrue(acquired.wait(timeout=5))
                    contenders = [pool.submit(self.submit, client=client) for client in clients[1:]]
                    responses = [request.result(timeout=5) for request in contenders]
                finally:
                    release.set()
                self.assertEqual(winner.result(timeout=5).status_code, 200)
        for response in responses:
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.json['message'], 'Please wait a moment before resubmitting.')
        with app.app_context():
            self.assertEqual(Solve.query.one().user_id, 2)
            self.assertEqual(Submission.query.count(), 1)

    def test_alternate_flags_solve_once_and_every_challenge_is_open(self):
        with app.app_context():
            other = self.add_challenge('Other', flag='other')
            db.session.add_all([
                ChallengeFlag(challenge_id=1, flag_value=FLAG, flag_label='Primary Flag'),
                ChallengeFlag(challenge_id=1, flag_value='alt-one'),
                ChallengeFlag(challenge_id=1, flag_value='alt-two'),
            ])
            db.session.commit()
        self.assertEqual(self.player.get(f'/challenges/{other}/api').status_code, 200)
        response = self.submit('alt-one')
        self.assertEqual(response.status_code, 200, response.json)
        self.assertNotIn('unlocked_challenges', response.json)
        repeat = self.submit('alt-two')
        self.assertEqual(repeat.status_code, 400)
        self.assertEqual(repeat.json['message'], 'This challenge has already been solved')
        with app.app_context():
            self.assertEqual(Solve.query.count(), 1)

    def test_static_and_dynamic_points_after_one_two_and_many_solves(self):
        with app.app_context():
            static = self.add_challenge('Static', flag=FLAG, is_dynamic=False, initial_points=137,
                                        minimum_points=50, decay_solves=3)
            logarithmic = self.add_challenge('Logarithmic', flag=FLAG, is_dynamic=True, initial_points=500,
                                             minimum_points=100, decay_solves=3)
            parabolic = self.add_challenge('Parabolic', flag=FLAG, is_dynamic=True, initial_points=500,
                                          minimum_points=100, decay_solves=3)
            db.session.commit()
            Settings.set('first_blood_bonus', 0, 'int')
        players = [(2, self.player), *self.add_players(3)]
        previous_total = 0
        for challenge, decay, scores in (
            (static, 'logarithmic', (137, 137, 137, 137)),
            (logarithmic, 'logarithmic', (500, 300, 183, 100)),
            (parabolic, 'parabolic', (500, 456, 323, 100)),
        ):
            with app.app_context():
                Settings.set('decay_function', decay)
            for solve_count, ((_, client), value) in enumerate(zip(players, scores), 1):
                with self.subTest(decay=decay, challenge=challenge, solves=solve_count):
                    response = self.submit(client=client, challenge=challenge)
                    self.assertEqual(response.status_code, 200, response.json)
                    catalog = self.get_json(client, '/challenges/api/catalog')['challenges']
                    self.assertEqual(next(row['points'] for row in catalog if row['id'] == challenge), value)
                    # Each player scores the current value of each challenge they solved.
                    self.assertEqual(
                        {row['id']: row['score'] for row in self.scoreboard()},
                        {
                            player_id: previous_total + (value if i < solve_count else 0)
                            for i, (player_id, _) in enumerate(players)
                        },
                    )
            previous_total += scores[-1]

    def test_first_blood_bonus_counts_once_for_static_and_dynamic(self):
        with app.app_context():
            dynamic = self.add_challenge('Dynamic bonus', flag=FLAG, is_dynamic=True, initial_points=500,
                                        minimum_points=100, decay_solves=3)
            db.session.commit()
            Settings.set('decay_function', 'logarithmic')
            Settings.set('first_blood_bonus', 25, 'int')
        (other_id, other), = self.add_players(1)
        for challenge, base in ((1, 100), (dynamic, 500)):
            admin_test = self.submit(client=self.admin, challenge=challenge)
            self.assertTrue(admin_test.json['test'])
            first = self.submit(challenge=challenge)
            self.assertEqual(first.status_code, 200, first.json)
            self.assertTrue(first.json['first_blood'])
            self.assertEqual(first.json['points'], base + 25)
            second = self.submit(client=other, challenge=challenge)
            self.assertEqual(second.status_code, 200, second.json)
            self.assertFalse(second.json['first_blood'])
            self.assertEqual(self.submit(challenge=challenge).status_code, 400)
        self.assertEqual(
            [(row['id'], row['score'], row['first_bloods']) for row in self.scoreboard(self.admin)],
            [(2, 450, 2), (other_id, 400, 0)],
        )
        with app.app_context():
            self.assertEqual(Solve.query.filter_by(is_first_blood=True).count(), 2)

    def adjust_points(self, user_id, points):
        response = self.admin.post(f'/admin/users/{user_id}/adjust-points', headers=self.headers,
                                   json={'points': points, 'reason': 'Triage adjustment'})
        self.assertEqual(response.status_code, 200, response.json)
        return response.json['new_score']

    def assert_activity_score(self, score):
        activity = self.admin.get('/admin/users/2/activity')
        self.assertEqual(activity.status_code, 200)
        self.assertRegex(activity.text, rf'<dt>Score</dt>\s*<dd class="ca-stat-value">{score}</dd>')
        return activity.text

    def test_hint_cost_and_positive_and_negative_adjustments(self):
        with app.app_context():
            db.session.get(Hint, 1).cost = 12
            db.session.commit()
        self.assertEqual(self.submit().status_code, 200)
        self.assertEqual(self.scoreboard()[0]['score'], 100)
        unlock = self.player.post('/hints/1/unlock', headers=self.headers)
        self.assertEqual(unlock.status_code, 200)
        self.assertEqual(unlock.json['new_score'], 88)
        self.assertEqual(self.scoreboard()[0]['score'], 88)
        for points, score in ((15, 103), (-9, 94)):
            with self.subTest(points=points):
                self.assertEqual(self.adjust_points(2, points), score)
                self.assertEqual(self.get_json(self.player, '/api/profile')['total_score'], score)
                self.assertEqual(self.scoreboard()[0]['score'], score)
                self.assertRegex(self.assert_activity_score(score),
                                 rf'<td>Manual adjustment</td>\s*<td>[^<]*</td>\s*'
                                 rf'<td class="text-end">{re.escape(f"{points:+d}")}</td>')

    def test_score_matches_profile_header_leaderboard_and_admin_pages(self):
        with app.app_context():
            challenge = db.session.get(Challenge, 1)
            challenge.is_dynamic = True
            challenge.decay_solves = 2
            db.session.get(Hint, 1).cost = 7
            db.session.commit()
            Settings.set('decay_function', 'parabolic')
            Settings.set('first_blood_bonus', 23, 'int')
        (_, other), = self.add_players(1)
        self.assertEqual(self.submit().status_code, 200)
        self.assertEqual(self.submit(client=other).status_code, 200)
        self.assertEqual(self.player.post('/hints/1/unlock', headers=self.headers).status_code, 200)
        expected = 104  # 88 decayed points + 23 first-blood points - 7 hint points
        self.assertEqual(self.get_json(self.player, '/api/profile')['total_score'], expected)
        page = self.player.get('/profile')
        self.assertEqual(page.status_code, 200)
        self.assertIn(f'<span class="ca-header-points">{expected} pts</span>', page.text)
        for client in (self.player, self.admin):
            self.assertEqual(next(row['score'] for row in self.scoreboard(client) if row['id'] == 2), expected)
        users = self.admin.get('/admin/users')
        self.assertEqual(users.status_code, 200)
        player_row = re.search(r'<tr id="user-2".*?</tr>', users.text, re.DOTALL).group()
        self.assertIn(f'<td class="text-end">{expected}</td>', player_row)
        self.assert_activity_score(expected)

    def test_delete_challenge_removes_solves_hint_costs_and_cached_scores(self):
        with app.app_context():
            keeper = self.add_challenge('Keep this challenge', flag=FLAG, is_dynamic=False, initial_points=35)
            db.session.get(Hint, 1).cost = 12
            db.session.commit()
        (other_id, other), = self.add_players(1)
        for client in (self.player, other):
            self.assertEqual(self.submit(client=client).status_code, 200)
            self.assertEqual(client.post('/hints/1/unlock', headers=self.headers).status_code, 200)
        self.assertEqual(self.submit(challenge=keeper).status_code, 200)
        self.assertEqual({row['id']: row['score'] for row in self.scoreboard()}, {2: 123, other_id: 88})
        self.assertTrue(cache_service.redis_client.exists('scoreboard:individual'))

        with patch('routes.admin.file_storage.delete_challenge_files'):
            response = self.admin.post('/admin/challenges/1/delete', headers=self.headers)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertTrue(response.json['success'])
        self.assertFalse(cache_service.redis_client.exists('scoreboard:individual'))
        self.assertEqual({row['id']: row['score'] for row in self.scoreboard()}, {2: 35, other_id: 0})
        for client, score in ((self.player, 35), (other, 0)):
            self.assertEqual(self.get_json(client, '/api/profile')['total_score'], score)
        with app.app_context():
            self.assertEqual(Solve.query.one().challenge_id, keeper)
            self.assertEqual(HintUnlock.query.count(), 0)

    def test_tie_break_uses_earlier_last_challenge_solve(self):
        with app.app_context():
            second = self.add_challenge('Second static challenge', flag=FLAG, is_dynamic=False, initial_points=45)
            db.session.commit()
        (other_id, other), = self.add_players(1)
        for client in (self.player, other):
            for challenge in (1, second):
                self.assertEqual(self.submit(client=client, challenge=challenge).status_code, 200)
        with app.app_context():
            for user_id, challenge, day in ((2, 1, 1), (other_id, 1, 2), (other_id, second, 3), (2, second, 4)):
                Solve.query.filter_by(user_id=user_id, challenge_id=challenge).one().solved_at = datetime(2025, 1, day)
            db.session.commit()
        self.assertEqual([(row['id'], row['rank']) for row in self.scoreboard()], [(other_id, 1), (2, 2)])
        self.assertEqual(self.adjust_points(2, 7), 152)
        self.assertEqual(self.adjust_points(other_id, 7), 152)
        self.assertEqual([(row['id'], row['rank']) for row in self.scoreboard()], [(other_id, 1), (2, 2)])
