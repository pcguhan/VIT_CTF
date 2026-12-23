from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.ui_fixture import app, seed
from models import db
from models.challenge import Challenge
from models.container import ContainerInstance
from models.file import ChallengeFile
from models.hint import Hint, HintUnlock
from models.notification_read import NotificationRead
from models.settings import Settings
from models.submission import Solve
from models.user import User
from services.container_manager import container_orchestrator
from services.websocket import socketio


FLAG = 'VIT{local_preview}'


class PhaseF2ChallengesAndStandings(unittest.TestCase):
    def setUp(self):
        seed()
        self.player = app.test_client()
        self.admin = app.test_client()
        self.headers = {'X-CSRF-Token': 'triage-t3-token'}
        for client, identity in ((self.player, '2:fixture-player'), (self.admin, '1:fixture-admin')):
            with client.session_transaction() as session:
                session['_user_id'] = identity
                from tests.ui_fixture import register_test_session
                register_test_session(session)
                session['_fresh'] = True
                session['_csrf_token'] = self.headers['X-CSRF-Token']
        self.emit = self.enterContext(patch.object(socketio, 'emit'))
        self.enterContext(patch.object(container_orchestrator, '_ensure_docker_client'))
        self.enterContext(patch.object(container_orchestrator, 'docker_client', None))
        self.uploads = Path(self.enterContext(TemporaryDirectory(dir='.'))).resolve()
        self.enterContext(patch.dict(app.config, {'UPLOAD_FOLDER': str(self.uploads)}))

    def post(self, client, path, **kwargs):
        return client.post(path, headers=self.headers, **kwargs)

    def catalog(self, client):
        response = client.get('/labs/api/catalog')
        self.assertEqual(response.status_code, 200)
        return response.json

    def catalog_ids(self, client):
        return {challenge['id'] for challenge in self.catalog(client)['challenges']}

    def challenge(self, name, **kwargs):
        challenge = Challenge(name=name, description='Fixture challenge', category='Web', flag=FLAG, **kwargs)
        db.session.add(challenge)
        db.session.flush()
        hint = Hint(challenge_id=challenge.id, content='Private hint')
        filename = f'attachment-{challenge.id}.txt'
        path = self.uploads / filename
        path.write_text('Private attachment', encoding='utf-8')
        db.session.add_all([
            hint,
            ChallengeFile(challenge_id=challenge.id, original_filename=filename, stored_filename=filename,
                          relative_path=filename, filepath=str(path)),
        ])
        db.session.flush()
        return challenge, hint.id, filename

    def assert_player_cannot_access_challenge(self, challenge_id, hint_id, filename):
        for path in (
            f'/labs/{challenge_id}/api', f'/hints/challenge/{challenge_id}',
            f'/files/{filename}', f'/container/status?challenge_id={challenge_id}',
        ):
            with self.subTest(path=path):
                self.assertEqual(self.player.get(path).status_code, 404)
        for action in ('start', 'revert'):
            response = self.post(self.player, f'/container/{action}', json={'challenge_id': challenge_id})
            self.assertEqual(response.status_code, 404)
        self.assertEqual(self.post(self.player, f'/hints/{hint_id}/unlock').status_code, 404)

    def test_unavailable_challenges_are_excluded_from_player_endpoints(self):
        with app.app_context():
            targets = []
            for name, state in (
                ('Unpublished', {'is_visible': False}),
                ('Disabled', {'is_enabled': False}),
            ):
                challenge, hint_id, filename = self.challenge(name, **state)
                db.session.add(ContainerInstance(
                    challenge_id=challenge.id, user_id=2, container_id=f'fixture-{challenge.id}',
                    container_name=f'fixture-{challenge.id}', docker_image='fixture:image',
                    port=8000, status='running', session_id=f'fixture-session-{challenge.id}',
                    expires_at=datetime.utcnow() + timedelta(hours=1),
                ))
                targets.append((challenge.id, hint_id, filename))
            db.session.commit()

        self.assertEqual(self.catalog_ids(self.player), {1})
        self.assertEqual(self.catalog_ids(self.admin), {1})
        self.assertEqual(self.player.get('/container/my-containers').json['containers'], [])
        for challenge_id, hint_id, filename in targets:
            with self.subTest(challenge_id=challenge_id):
                self.assert_player_cannot_access_challenge(challenge_id, hint_id, filename)
                self.assertEqual(self.admin.get(f'/labs/{challenge_id}/api').status_code, 200)
                self.assertEqual(self.admin.get(f'/hints/challenge/{challenge_id}').status_code, 200)
                with self.admin.get(f'/files/{filename}') as attachment:
                    self.assertEqual(attachment.data, b'Private attachment')
                status = self.admin.get(f'/container/status?challenge_id={challenge_id}')
                self.assertEqual(status.status_code, 200)

    def test_disabling_lab_refreshes_and_hides_it_from_both_catalogs(self):
        response = self.post(self.admin, '/admin/labs/1/toggle-enabled')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json['is_enabled'])
        self.assertEqual(self.catalog_ids(self.player), set())
        self.assertEqual(self.catalog_ids(self.admin), set())
        self.assertIn('Inspect the request', self.admin.get('/admin/labs').text)
        self.emit.assert_any_call('challenge_update', {'refresh': True},
                                  namespace='/live', to='scoreboard_authenticated')
        self.assertTrue(self.post(self.admin, '/admin/labs/1/toggle-enabled').json['is_enabled'])
        self.assertEqual(self.catalog_ids(self.player), {1})

    def test_every_published_challenge_is_open_without_solving_another(self):
        with app.app_context():
            second, _, _ = self.challenge('Second challenge')
            second_id = second.id
            db.session.commit()

        catalog = self.catalog(self.player)
        self.assertNotIn('act_system', catalog)
        self.assertEqual(self.catalog_ids(self.player), {1, second_id})
        self.assertIn('Second challenge', self.player.get('/labs/').text)
        self.assertEqual(self.player.get(f'/labs/{second_id}/api').status_code, 200)
        response = self.post(self.player, f'/labs/{second_id}/submit', data={'flag': 'wrong'})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json['message'], 'Incorrect flag')

    def test_inactive_events_show_status_and_block_player_actions_but_allow_admin_preview(self):
        future = datetime.utcnow() + timedelta(days=1)
        past = datetime.utcnow() - timedelta(days=1)
        with patch.object(container_orchestrator, 'start_container', return_value={'success': True}) as start:
            for status, starts, ends, paused, banner, refusal in (
                ('not_started', future, None, False, 'Event Starts In:', 'has not started'),
                ('paused', past, None, True, 'Lab access is paused', 'is currently paused'),
                ('ended', past, past, False, 'Lab session has ended', 'has ended'),
            ):
                with self.subTest(status=status):
                    with app.app_context():
                        Settings.set('ctf_start_time', starts, 'datetime')
                        Settings.set('ctf_end_time', ends, 'datetime')
                        Settings.set('ctf_paused', paused, 'bool')
                    catalog = self.catalog(self.player)
                    self.assertEqual(catalog['status'], status)
                    self.assertEqual(catalog['challenges'], [])
                    page = self.player.get('/labs/')
                    self.assertIn(banner, page.text)
                    self.assertNotIn('Inspect the request', page.text)
                    self.assertEqual(self.player.get('/labs/1').status_code, 302)
                    self.assertEqual(self.player.get('/labs/1/api').status_code, 403)
                    denied = self.post(self.player, '/labs/1/submit', data={'flag': FLAG})
                    self.assertEqual(denied.status_code, 403)
                    self.assertIn(refusal, denied.json['message'])
                    self.assertEqual(self.player.get('/hints/challenge/1').status_code, 404)
                    self.assertEqual(self.post(self.player, '/hints/1/unlock').status_code, 404)
                    self.assertEqual(self.post(self.player, '/container/start', json={'challenge_id': 1}).status_code, 403)
                    start.assert_not_called()

                    self.assertEqual(self.catalog_ids(self.admin), {1})
                    self.assertIn('Inspect the request', self.admin.get('/labs/').text)
                    self.assertIn('content', self.admin.get('/hints/challenge/1').json['hints'][0])
                    self.assertTrue(self.post(self.admin, '/labs/1/submit', data={'flag': FLAG}).json['test'])
                    self.assertEqual(self.post(self.admin, '/container/start', json={'challenge_id': 1}).status_code, 200)
                    self.assertEqual(start.call_args.kwargs['user_id'], 1)
                    start.reset_mock()

    def test_hint_prerequisite_and_duplicate_unlock_are_enforced(self):
        with app.app_context():
            dependent = Hint(challenge_id=1, content='The next clue', cost=5, order=2, requires_hint_id=1)
            db.session.add(dependent)
            db.session.flush()
            path = f'/hints/{dependent.id}/unlock'
            db.session.commit()
        denied = self.post(self.player, path)
        self.assertEqual(denied.status_code, 400)
        self.assertIn('first', denied.json['message'])
        self.assertNotIn('content', denied.json)
        self.assertEqual(self.post(self.player, '/hints/1/unlock').status_code, 200)
        unlocked = self.post(self.player, path)
        self.assertEqual(unlocked.status_code, 200)
        self.assertEqual(unlocked.json['new_score'], -5)
        duplicate = self.post(self.player, path)
        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(duplicate.json['message'], 'Hint already unlocked')
        self.assertEqual(self.player.get('/api/profile').json['total_score'], -5)

    def test_free_hint_content_is_returned_only_after_player_unlock(self):
        for path in ('/hints/challenge/1', '/labs/1/api'):
            self.assertNotIn('content', self.player.get(path).json['hints'][0])
            self.assertIn('content', self.admin.get(path).json['hints'][0])
        self.assertEqual(self.post(self.admin, '/hints/1/unlock').status_code, 400)
        response = self.post(self.player, '/hints/1/unlock')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['new_score'], 0)
        for path in ('/hints/challenge/1', '/labs/1/api'):
            hint = self.player.get(path).json['hints'][0]
            self.assertTrue(hint['unlocked'])
            self.assertEqual(hint['content'], response.json['content'])
        with app.app_context():
            self.assertEqual(HintUnlock.query.one().cost_paid, 0)

    def set_scoreboard(self, *, visible=True, frozen=False):
        form = {'config_section': 'scoreboard'}
        if visible:
            form['scoreboard_visible'] = 'on'
        if frozen:
            form['scoreboard_frozen'] = 'on'
        response = self.post(self.admin, '/admin/settings/event-config', data=form)
        self.assertEqual(response.status_code, 302)

    def standings(self, client):
        response = client.get('/scoreboard/api/view')
        self.assertEqual(response.status_code, 200)
        return response.json

    def test_scoreboard_visibility_toggle_emits_and_updates_player_view(self):
        for visible in (False, True):
            with self.subTest(visible=visible):
                self.set_scoreboard(visible=visible)
                self.emit.assert_any_call('scoreboard_visibility', {'visible': visible},
                                          namespace='/live', to='scoreboard_authenticated')
                view = self.standings(self.player)
                self.assertEqual(view['visible'], visible)
                self.assertEqual([row['id'] for row in view['rows']], [2] if visible else [])
                self.assertEqual([row['id'] for row in self.standings(self.admin)['rows']], [2])

    def test_scoreboard_freeze_preserves_player_snapshot_and_admin_live_view(self):
        self.set_scoreboard(frozen=True)
        snapshot = self.standings(self.player)
        self.assertTrue(snapshot['frozen_at'])
        self.assertEqual(snapshot['rows'][0]['score'], 0)
        self.emit.assert_any_call('scoreboard_freeze', {'frozen': True},
                                  namespace='/live', to='scoreboard_authenticated')

        solved = self.post(self.player, '/labs/1/submit', data={'flag': FLAG})
        self.assertEqual(solved.status_code, 200)
        live = self.standings(self.admin)
        self.assertEqual(live['rows'][0]['score'], solved.json['points'])
        self.assertEqual(self.standings(self.player), snapshot)
        self.emit.assert_any_call('scoreboard_update', live['rows'], namespace='/live', to='scoreboard_admin')

        self.set_scoreboard()
        unfrozen = self.standings(self.player)
        self.assertIsNone(unfrozen['frozen_at'])
        self.assertEqual(unfrozen['rows'], live['rows'])
        self.emit.assert_any_call('scoreboard_freeze', {'frozen': False},
                                  namespace='/live', to='scoreboard_authenticated')

    def test_nearby_view_reaches_beyond_top_100(self):
        with app.app_context():
            for i in range(105):
                entrant = User(username=f'ranked-{i}', email=f'ranked-{i}@vitstudent.ac.in')
                db.session.add(Solve(user=entrant, points_earned=10))
            db.session.commit()
        standings = self.standings(self.player)
        self.assertEqual(len(standings['rows']), 100)
        self.assertEqual([row['rank'] for row in standings['nearby']], [104, 105, 106])
        self.assertEqual(standings['nearby'][-1], standings['me'])
        self.assertEqual(standings['me']['id'], 2)

    def test_admin_flag_test_does_not_add_a_solve_or_a_standings_entry(self):
        result = self.post(self.admin, '/labs/1/submit', data={'flag': FLAG})
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json['test'])
        self.emit.assert_not_called()
        with app.app_context():
            self.assertEqual(Solve.query.count(), 0)
        for client in (self.player, self.admin):
            self.assertEqual([row['id'] for row in self.standings(client)['rows']], [2])

    def test_notification_delivery_read_delete_and_sound_setting(self):
        self.assertEqual(self.player.get('/api/notifications').json['unread'], 0)
        for title, sound in (('Audible notice', True), ('Silent notice', False)):
            with self.subTest(sound=sound):
                form = {'title': title, 'body': 'Fixture notification'}
                if sound:
                    form['play_sound'] = 'true'
                sent = self.post(self.admin, '/admin/notifications', data=form)
                self.assertEqual(sent.status_code, 302)
                inbox = self.player.get('/api/notifications').json
                self.assertEqual(inbox['unread'], 1)
                notification, = inbox['notifications']
                self.assertEqual(notification['title'], title)
                self.assertFalse(notification['read'])
                self.assertIs(notification['play_sound'], sound)
                self.emit.assert_called_once_with('notification',
                                                  {k: v for k, v in notification.items() if k != 'read'},
                                                  namespace='/live', to='scoreboard_authenticated')
                self.emit.reset_mock()

                path = f"/api/notifications/{notification['id']}"
                for _ in range(2):
                    self.assertEqual(self.post(self.player, path + '/read').status_code, 200)
                inbox = self.player.get('/api/notifications').json
                self.assertEqual(inbox['unread'], 0)
                self.assertTrue(inbox['notifications'][0]['read'])
                self.assertEqual(self.admin.get('/api/notifications').json['unread'], 1)
                self.assertEqual(self.post(self.player, path + '/delete').status_code, 403)
                self.emit.assert_not_called()

                self.assertEqual(self.post(self.admin, path + '/delete').status_code, 200)
                self.emit.assert_called_once_with('notification_deleted', {'id': notification['id']},
                                                  namespace='/live', to='scoreboard_authenticated')
                self.emit.reset_mock()
                self.assertEqual(self.player.get('/api/notifications').json['notifications'], [])
                with app.app_context():
                    self.assertEqual(NotificationRead.query.count(), 0)
