import re
import unittest
from base64 import urlsafe_b64encode
from unittest.mock import patch

from tests.ui_fixture import app, seed
from models import db
from models.challenge import Challenge
from services.cache import cache_service
from services.container_manager import container_orchestrator
from utils.flag_hmac import generate_hmac_flag


class DynamicDockerFlagSubmissions(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()
        self.login()
        self.csrf_token = self.token('/profile')
        self.enterContext(patch.object(container_orchestrator, '_ensure_docker_client'))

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

    def create_docker_challenge(self, flag, case_sensitive=True):
        with app.app_context():
            challenge = Challenge(
                name='Docker flag challenge',
                description='A challenge with a per-participant flag.',
                category='Web',
                flag=flag,
                flag_case_sensitive=case_sensitive,
                docker_enabled=True,
                initial_points=125,
                is_dynamic=False,
            )
            db.session.add(challenge)
            db.session.commit()
            return challenge.id

    def submit(self, challenge_id, flag):
        return self.client.post(
            f'/labs/{challenge_id}/submit',
            data={'flag': flag},
            headers={'X-CSRF-Token': self.csrf_token},
        )

    def test_custom_prefix_without_redis_mapping_is_scoped_to_user(self):
        cid = self.create_docker_challenge('flag{placeholder}')
        redis = cache_service.redis_client
        self.assertFalse(redis.exists(f'dynamic_flag_mapping:{cid}:user_2'))

        response = self.submit(cid, generate_hmac_flag(cid, None, 1, 'flag'))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json['message'], 'Incorrect flag')

        redis.delete(f'solve_lock:{cid}:2')
        response = self.submit(cid, generate_hmac_flag(cid, None, 2, 'flag'))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json['success'], response.json)
        self.assertEqual(response.json['points'], 125)
        self.assertEqual(self.client.get('/scoreboard/api/data').json[0]['score'], 125)

    def test_vit_prefix_without_redis_mapping(self):
        cid = self.create_docker_challenge('VIT{placeholder}')
        response = self.submit(cid, generate_hmac_flag(cid, None, 2))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json['success'], response.json)

    def test_uppercase_hmac_requires_case_insensitive_challenge(self):
        for case_sensitive, status in [(True, 400), (False, 200)]:
            with self.subTest(case_sensitive=case_sensitive):
                cid = self.create_docker_challenge('flag{placeholder}', case_sensitive)
                flag = generate_hmac_flag(cid, None, 2, 'flag')
                response = self.submit(cid, flag.upper())
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json['success'], not case_sensitive)

    def test_only_pre_hmac_flags_can_match_cached_values(self):
        cid = self.create_docker_challenge('flag{placeholder}')
        mapping_key = f'dynamic_flag_mapping:{cid}:user_2'
        old_prefix_flag = generate_hmac_flag(cid, None, 2, 'VIT')
        cache_service.set(mapping_key, old_prefix_flag)
        response = self.submit(cid, old_prefix_flag)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json['message'], 'Incorrect flag')

        payload = urlsafe_b64encode(f'{cid}:user_2:12345'.encode()).decode().rstrip('=')
        legacy_flag = f'flag{{{payload}}}'
        cache_service.set(mapping_key, legacy_flag)
        cache_service.redis_client.delete(f'solve_lock:{cid}:2')
        response = self.submit(cid, legacy_flag)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json['success'], response.json)
