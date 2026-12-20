import json
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from sqlalchemy import event

from tests.ui_fixture import app, seed
from models import db
from models.branching import ChallengeFlag
from models.challenge import Challenge
from models.file import ChallengeFile
from models.settings import Settings
from models.submission import Solve
from models.user import User
from services.cache import cache_service
from utils.identity import first_name, initials, split_vit_name


FULL_NAME = 'ANIRUDH REDDY B 24BYB1004'
DISPLAY_NAME = 'Anirudh Reddy B'
FLAG = 'VIT{local_preview}'
BRANCH_FLAG = 'flag{private_branch_answer}'


class IdentityTests(unittest.TestCase):
    def test_vit_names(self):
        cases = [
            (FULL_NAME, DISPLAY_NAME, '24BYB1004', 'Anirudh', 'AR'),
            ('anirudh reddy b (24byb1004)', DISPLAY_NAME, '24BYB1004', 'Anirudh', 'AR'),
            ('Jane Doe', 'Jane Doe', None, 'Jane', 'JD'),
            (None, 'Participant', None, 'Participant', 'P'),
            ('', 'Participant', None, 'Participant', 'P'),
            ('VIT.STUDENT', 'Participant', None, 'Participant', 'P'),
            ('  aNiRuDh   reddy  b \t 24byb1004 ', DISPLAY_NAME, '24BYB1004', 'Anirudh', 'AR'),
            ('(24byb1004)', 'Participant', '24BYB1004', 'Participant', 'P'),
        ]
        for full_name, display_name, reg_no, first, letters in cases:
            with self.subTest(full_name=full_name):
                self.assertEqual(split_vit_name(full_name, 'vit.student'), (display_name, reg_no))
                self.assertEqual(first_name(display_name), first)
                self.assertEqual(initials(display_name), letters)
        self.assertEqual(first_name(''), '')
        self.assertEqual(initials(''), '')


class BackendFieldTests(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()
        with app.app_context():
            db.session.get(User, 2).full_name = FULL_NAME
            db.session.commit()

    def login(self, admin=False):
        with self.client.session_transaction() as session:
            session['_user_id'] = '1:fixture-admin' if admin else '2:fixture-player'
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True

    def get_json(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        self.assertNotIn(FLAG, response.text, path)
        self.assertNotIn(BRANCH_FLAG, response.text, path)
        return response.json

    def test_session_fields_and_setting_types(self):
        session = self.get_json('/api/session')
        self.assertIsNone(session['user'])
        self.assertEqual(session['event']['subtitle'], '')
        self.assertEqual(session['event']['first_blood_bonus'], 0)
        self.assertNotIn('act_system', session['event'])

        with app.app_context():
            Settings.set('event_subtitle', 'Fall Semester')
            Settings.set('first_blood_bonus', '25')
        self.login()
        session = self.get_json('/api/session')
        user = session['user']
        self.assertEqual(user['full_name'], FULL_NAME)
        self.assertEqual(user['public_name'], DISPLAY_NAME)
        self.assertEqual(user['reg_no'], '24BYB1004')
        self.assertEqual(user['first_name'], 'Anirudh')
        self.assertEqual(user['initials'], 'AR')
        self.assertEqual(session['event']['subtitle'], 'Fall Semester')
        self.assertEqual(session['event']['first_blood_bonus'], 25)

    def test_admin_subtitle_save_and_clear(self):
        self.login(admin=True)
        token = self.get_json('/api/session')['csrf_token']
        subtitle = 'FALL SEMESTER 2026–27'
        for data, expected in [
            ({'event_subtitle': f' {subtitle} '}, subtitle),
            ({}, subtitle),
            ({'event_subtitle': ''}, ''),
        ]:
            with self.subTest(data=data):
                response = self.client.post('/admin/settings/event-config', data=data,
                                            headers={'X-CSRF-Token': token})
                self.assertEqual(response.status_code, 302)
                self.assertEqual(self.get_json('/api/session')['event']['subtitle'], expected)
                page = self.client.get('/admin/settings')
                self.assertEqual(page.status_code, 200)
                self.assertIn('name="event_subtitle"', page.text)
                self.assertIn(f'value="{expected}" aria-describedby="event_subtitle_help"', page.text)
                self.assertIn(f'Shown above the welcome heading, e.g. {subtitle}', page.text)

    def test_scoreboard_me_uses_full_live_rows_and_admin_has_no_rank(self):
        with app.app_context():
            for index in range(100):
                entrant = User(username=f'entrant-{index}', email=f'entrant-{index}@vitstudent.ac.in')
                db.session.add(Solve(user=entrant, points_earned=1))
            db.session.add(Solve(user_id=1, challenge_id=1, points_earned=100, is_first_blood=True))
            db.session.commit()
        self.login()
        scoreboard = self.get_json('/scoreboard/api/view')
        self.assertEqual(len(scoreboard['rows']), 100)
        me = scoreboard['me']
        self.assertNotIn(me, scoreboard['rows'])
        self.assertIn(me, scoreboard['nearby'])
        self.assertEqual(me['rank'], 101)
        self.assertEqual(me['id'], 2)
        self.assertEqual(me['name'], DISPLAY_NAME)
        self.assertEqual(me['public_name'], DISPLAY_NAME)
        self.assertEqual(me['reg_no'], '24BYB1004')
        self.assertEqual(self.get_json('/api/profile')['rank'], 101)

        self.login(admin=True)
        self.assertIsNone(self.get_json('/scoreboard/api/view')['me'])
        progress = self.get_json('/api/profile')
        self.assertIsNone(progress['rank'])
        self.assertIs(progress['is_admin'], True)
        self.assertEqual(progress['total_score'], 0)
        self.assertEqual(progress['first_bloods'], 0)

    def test_legacy_frozen_and_cached_rows_gain_identity(self):
        old_row = {'id': 2, 'name': 'preview-player', 'affiliation': FULL_NAME, 'rank': 1, 'score': 25,
                   'display_name': 'Legacy alias', 'reg_no': 'stale', 'username': 'preview-player', 'avatar_url': None}
        snapshot = json.dumps({'at': '2026-11-21T00:00:00Z', 'rows': [old_row]})
        self.login()
        with app.app_context():
            cache_service.set('scoreboard:individual', {'admin_ids': [1], 'rows': [old_row]}, ttl=60)
        expected = {'id': 2, 'name': DISPLAY_NAME, 'public_name': DISPLAY_NAME, 'rank': 1, 'score': 25,
                    'reg_no': '24BYB1004', 'avatar_url': None}
        self.assertEqual(self.get_json('/scoreboard/api/view')['me'], expected)
        with app.app_context():
            Settings.set('scoreboard_snapshot', snapshot)
        scoreboard = self.get_json('/scoreboard/api/view')
        self.assertEqual(scoreboard['rows'], [expected])
        self.assertEqual(scoreboard['me'], expected)
        self.assertEqual(scoreboard['frozen_at'], '2026-11-21T00:00:00Z')
        self.assertEqual(self.get_json('/api/profile')['rank'], 1)
        with app.app_context():
            self.assertEqual(Settings.get('scoreboard_snapshot'), snapshot)

    def test_profile_catalog_points_and_scoreboard_visibility(self):
        with app.app_context():
            Settings.set('first_blood_bonus', 25, 'int')
            main = db.session.get(Challenge, 1)
            main.is_dynamic = True
            main.decay_solves = 2
            other = User(username='other', email='other@vitstudent.ac.in')
            challenges = [
                Challenge(name='Second', is_enabled=True),
                Challenge(name='Disabled', is_enabled=False),
                Challenge(name='Invisible', is_visible=False),
            ]
            for challenge in challenges:
                challenge.category = 'Web'
                challenge.description = 'Catalog visibility fixture'
                challenge.flag = 'private_catalog_answer'
                challenge.initial_points = 40
                challenge.is_dynamic = False
            db.session.add_all(challenges)
            db.session.add_all([
                Solve(user_id=2, challenge_id=1, points_earned=125, is_first_blood=True),
                Solve(user=other, challenge_id=1, points_earned=100),
                Solve(user_id=2, points_earned=5, is_first_blood=True),
            ])
            db.session.commit()

        self.login()
        catalog = self.get_json('/labs/api/catalog')['challenges']
        self.assertEqual({item['name'] for item in catalog}, {'Inspect the request', 'Second'})
        points = sum(item['points'] for item in catalog)
        self.assertLess(points, 140)
        progress = self.get_json('/api/profile')
        self.assertEqual(progress['total_points_available'], points)
        self.assertEqual(progress['first_bloods'], 1)
        self.assertEqual(progress['challenges_solved'], 1)
        self.assertEqual(progress['rank'], 1)

        with app.app_context():
            Settings.set('scoreboard_visible', False, 'bool')
        self.assertIsNone(self.get_json('/api/profile')['rank'])
        self.assertIsNone(self.get_json('/scoreboard/api/view')['me'])
        self.assertEqual(self.get_json('/api/profile')['total_points_available'], points)
        with app.app_context():
            Settings.set('scoreboard_visible', True, 'bool')
            Settings.set('ctf_start_time', datetime.utcnow() + timedelta(days=1), 'datetime')
        self.assertIsNone(self.get_json('/api/profile')['rank'])
        self.assertIsNone(self.get_json('/scoreboard/api/view')['me'])
        self.assertEqual(self.get_json('/api/profile')['total_points_available'], 0)

    def test_challenge_files_and_earliest_participant_first_blood(self):
        self.login()
        detail = self.get_json('/labs/1/api')['challenge']
        self.assertNotIn('flag', detail)
        self.assertIsNone(detail['first_blood'])
        self.assertIs(detail['has_files'], False)
        self.assertIs(detail['flag_case_sensitive'], True)
        self.assertEqual(detail['flag_prefix'], 'VIT')
        self.assertIs(self.get_json('/labs/api/catalog')['challenges'][0]['has_files'], False)

        with app.app_context():
            db.session.get(Challenge, 1).flag_case_sensitive = False
            earlier = User(username='earlier', email='earlier@vitstudent.ac.in')
            later = User(username='later', email='later@vitstudent.ac.in')
            start = datetime(2026, 11, 20)
            db.session.add_all([
                Solve(user_id=1, challenge_id=1, points_earned=100, is_first_blood=True, solved_at=start),
                Solve(user=earlier, challenge_id=1, points_earned=100, solved_at=start),
                Solve(user=later, challenge_id=1, points_earned=100, is_first_blood=True, solved_at=start + timedelta(hours=2)),
                Solve(user_id=2, challenge_id=1, points_earned=100, is_first_blood=True, solved_at=start + timedelta(hours=1)),
                ChallengeFile(challenge_id=1, original_filename='test.txt', stored_filename='test.txt',
                              filepath='test.txt', relative_path='test.txt'),
                ChallengeFlag(challenge_id=1, flag_value=BRANCH_FLAG),
                Challenge(name='No files', description='Fixture', category='Web', flag='unbraced_answer'),
            ])
            db.session.commit()

        detail = self.get_json('/labs/1/api')['challenge']
        self.assertEqual(detail['first_blood'], {'name': DISPLAY_NAME, 'reg_no': '24BYB1004'})
        self.assertIs(detail['has_files'], True)
        self.assertIs(detail['flag_case_sensitive'], False)

        with app.app_context():
            file_queries = []

            def record_file_query(conn, cursor, statement, parameters, context, executemany):
                if 'FROM challenge_files' in statement:
                    file_queries.append(statement)

            event.listen(db.engine, 'before_cursor_execute', record_file_query)
            try:
                catalog = self.get_json('/labs/api/catalog')['challenges']
            finally:
                event.remove(db.engine, 'before_cursor_execute', record_file_query)
        self.assertEqual(len(file_queries), 1)
        self.assertIn('GROUP BY challenge_files.challenge_id', file_queries[0])
        self.assertEqual({item['name']: item['has_files'] for item in catalog},
                         {'Inspect the request': True, 'No files': False})
        self.assertTrue(all('flag' not in item for item in catalog))

    def test_flag_prefix_fallback_and_docker_helper(self):
        self.login()
        unbraced = 'secret_without_braces'
        with app.app_context():
            db.session.get(Challenge, 1).flag = unbraced
            db.session.commit()
        response = self.client.get('/labs/1/api')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['challenge']['flag_prefix'], 'flag')
        self.assertNotIn(unbraced, response.text)

        with app.app_context():
            challenge = db.session.get(Challenge, 1)
            challenge.flag = FLAG
            challenge.docker_enabled = True
            db.session.commit()
        self.assertEqual(self.get_json('/labs/1/api')['challenge']['flag_prefix'], 'VIT')
        with patch('services.container_manager.dynamic_flag_prefix', return_value='DockerPrefix') as prefix:
            self.assertEqual(self.get_json('/labs/1/api')['challenge']['flag_prefix'], 'DockerPrefix')
            prefix.assert_called_once()
            self.assertEqual(prefix.call_args.args[0].id, 1)


class FlagPrefixHint(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session['_user_id'] = '2:fixture-player'
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True

    def prefix_for(self, flag):
        from models import db
        from models.challenge import Challenge
        with app.app_context():
            challenge = db.session.get(Challenge, 1)
            challenge.flag = flag
            db.session.commit()
        return self.client.get('/labs/1/api').json['challenge']['flag_prefix']

    def test_only_conventional_prefixes_are_exposed(self):
        self.assertEqual(self.prefix_for('VIT{x}'), 'VIT')
        self.assertEqual(self.prefix_for(r'^CTF\{[a-z]+\}$'), 'flag')
        self.assertEqual(self.prefix_for('the_answer_is_hidden_here{x}'), 'flag')
        self.assertEqual(self.prefix_for('no-braces-at-all'), 'flag')
