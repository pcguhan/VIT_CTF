import hashlib
import io
from pathlib import Path
import re
import tarfile
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock
import zipfile

from tests.ui_fixture import app, seed

from models import db
from models.challenge import Challenge
from models.hint import Hint
from services import docker_builder


UPLOAD = '/admin/docker/uploads'


class DockerUploadRoutesTests(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(app.config, {
            'DOCKER_UPLOAD_FOLDER': str(self.root),
            'DOCKER_UPLOAD_MAX_MB': 1,
        }))
        self.docker = mock.MagicMock()
        self.docker.api.build.return_value = [{'stream': 'Build complete'}]
        self.docker.images.get.return_value.attrs = {
            'Config': {'ExposedPorts': {'8080/tcp': {}}},
        }
        self.enterContext(mock.patch.object(docker_builder, '_docker_client', return_value=self.docker))
        start_job = docker_builder.start_job
        self.start_job = self.enterContext(mock.patch.object(
            docker_builder, 'start_job', side_effect=lambda *args, **kwargs: start_job(
                *args, **kwargs, run_inline=True,
            ),
        ))

    def login(self, admin=True):
        with self.client.session_transaction() as session:
            session['_user_id'] = '1:fixture-admin' if admin else '2:fixture-player'
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True

    def token(self, path=f'{UPLOAD}/new'):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        return re.search(r'name="csrf-token" content="([^"]+)"', response.text)[1]

    def archive(self, manifest='name: Example\npoints: 100\nunknown_field: true\n'):
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, 'w') as archive:
            archive.writestr('Dockerfile', 'FROM scratch\nEXPOSE 8080\n')
            archive.writestr('challenge.yml', manifest)
        return payload.getvalue()

    def post_archive(self, payload, token, filename='example.zip'):
        return self.client.post(UPLOAD, data={
            'archive': (io.BytesIO(payload), filename),
            'csrf_token': token,
        }, headers={'Accept': 'application/json'})

    def upload(self):
        self.login()
        token = self.token()
        payload = self.archive()
        response = self.post_archive(payload, token)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json, token

    def test_upload_requires_admin_and_csrf(self):
        self.assertEqual(self.client.get(f'{UPLOAD}/new').status_code, 302)
        token = self.token('/login')
        self.login(admin=False)
        self.assertEqual(self.client.get(f'{UPLOAD}/new').status_code, 302)
        self.assertEqual(self.post_archive(self.archive(), token).status_code, 302)
        self.login()
        self.assertEqual(self.post_archive(self.archive(), 'invalid').status_code, 403)
        self.start_job.assert_not_called()

    def test_context_upload_and_job_status(self):
        upload, _ = self.upload()
        self.assertEqual(upload['kind'], 'context')
        self.assertEqual(upload['manifest'], {'name': 'Example', 'points': 100})
        self.assertIn('unknown_field', upload['warnings'][0])
        response = self.client.get(f"{UPLOAD}/{upload['job_id']}")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.cache_control.no_store)
        job = response.json
        self.assertEqual(job['status'], 'done')
        self.assertEqual(job['exposed_ports'], ['8080/tcp'])
        self.assertIn('Build complete', job['log'])
        self.assertEqual(job['sha256'], self.start_job.call_args.kwargs['sha256'])
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(self.client.get(f"{UPLOAD}/{'a' * 32}").status_code, 404)
        self.login(admin=False)
        self.assertEqual(self.client.get(f"{UPLOAD}/{upload['job_id']}").status_code, 302)

    def test_saved_image_upload(self):
        self.login()
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode='w') as archive:
            member = tarfile.TarInfo('manifest.json')
            member.size = 2
            archive.addfile(member, io.BytesIO(b'[]'))
        loaded = mock.MagicMock(tags=['original:latest'])
        self.docker.images.load.return_value = [loaded]
        response = self.post_archive(payload.getvalue(), self.token(), 'saved.tar')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json['kind'], 'image')
        job = self.client.get(f"{UPLOAD}/{response.json['job_id']}").json
        self.assertEqual(job['status'], 'done')
        self.assertEqual(job['sha256'], hashlib.sha256(payload.getvalue()).hexdigest())
        loaded.tag.assert_called_once()
        self.docker.api.build.assert_not_called()

    def test_invalid_and_oversized_archives_do_not_start_a_job(self):
        self.login()
        token = self.token()
        payloads = (
            (b'broken archive', 400),
            (self.archive('description: [unterminated'), 400),
            (b'x' * (1024 ** 2 + 1), 413),
        )
        for payload, status in payloads:
            with self.subTest(status=status):
                self.assertEqual(self.post_archive(payload, token).status_code, status)
        self.start_job.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_upload_limit_only_applies_to_archive_endpoint(self):
        self.login()
        token = self.token()
        with mock.patch.dict(app.config, {'DEFAULT_MAX_CONTENT_LENGTH': 128}):
            self.assertEqual(self.post_archive(self.archive(), token).status_code, 202)
            response = self.client.post('/admin/challenges/create', data={
                'csrf_token': token, 'description': 'x' * 256,
            })
            self.assertEqual(response.status_code, 413)

    def test_create_uses_the_built_tag_and_per_participant_flag(self):
        upload, token = self.upload()
        path = f"{UPLOAD}/{upload['job_id']}"
        job = self.client.get(path).json
        response = self.client.post(path + '/challenge', data={
            'csrf_token': token,
            'name': 'Uploaded challenge',
            'solve_pdf': (io.BytesIO(b'%PDF-1.4\n%%EOF'), 'solution.pdf'),
            'category': 'Local',
            'description': 'Read the headers.',
            'docker_enabled': 'false',
            'docker_image': 'other:latest',
            'docker_connection_info': 'http://{host}:{port}',
            'docker_flag_path': '/flag.txt',
            'flag_mode': 'dynamic',
            'flag_prefix': 'EXAMPLE',
            'flag': 'VIT{placeholder}',
            'additional_flags[]': 'VIT{extra}',
            'hint_content[]': 'Inspect the headers.',
            'hint_cost[]': '5',
        })
        self.assertEqual(response.status_code, 302)
        with app.app_context():
            challenge = Challenge.query.filter_by(name='Uploaded challenge').one()
            self.assertEqual(challenge.category, 'Local')
            self.assertEqual(challenge.solve_pdf.content, b'%PDF-1.4\n%%EOF')
            self.assertTrue(challenge.docker_enabled)
            self.assertEqual(challenge.docker_image, job['image'])
            self.assertEqual(challenge.docker_flag_path, '/flag.txt')
            self.assertRegex(challenge.flag, r'^EXAMPLE\{[0-9a-f]{48}\}$')
            self.assertIsNone(challenge.check_flag('VIT{placeholder}', user_id=2))
            self.assertIsNone(challenge.check_flag('VIT{extra}', user_id=2))
            self.assertEqual(Hint.query.filter_by(challenge_id=challenge.id).one().cost, 5)
            self.assertTrue(response.location.endswith(f'/challenges/{challenge.id}/edit'))

    def test_failed_build_cannot_create_a_challenge(self):
        self.docker.api.build.return_value = [{'error': 'Example build error'}]
        upload, token = self.upload()
        path = f"{UPLOAD}/{upload['job_id']}"
        job = self.client.get(path).json
        self.assertEqual(job['status'], 'error')
        self.assertIn('Example build error', job['log'][-1])
        self.assertEqual(self.client.post(path + '/challenge', data={'csrf_token': token}).status_code, 409)

    def test_create_without_description(self):
        upload, token = self.upload()
        response = self.client.post(f"{UPLOAD}/{upload['job_id']}/challenge", data={
            'csrf_token': token, 'name': 'No description', 'category': 'Web',
        })
        self.assertEqual(response.status_code, 302)
        with app.app_context():
            self.assertEqual(Challenge.query.filter_by(name='No description').one().description, '')

    def test_replace_image_requires_confirmation(self):
        with app.app_context():
            challenge = db.session.get(Challenge, 1)
            challenge.docker_enabled = True
            challenge.docker_image = 'old:latest'
            db.session.commit()
        upload, _ = self.upload()
        token = self.token(f'{UPLOAD}/new?challenge_id=1')
        path = f"{UPLOAD}/{upload['job_id']}"
        replace = path + '/replace/1'
        self.assertEqual(self.client.post(replace, data={'csrf_token': token}).status_code, 400)
        with app.app_context():
            self.assertEqual(db.session.get(Challenge, 1).docker_image, 'old:latest')
        response = self.client.post(replace, data={'csrf_token': token, 'confirm': 'true'})
        self.assertEqual(response.status_code, 302)
        job = self.client.get(path).json
        with app.app_context():
            challenge = db.session.get(Challenge, 1)
            self.assertEqual(challenge.docker_image, job['image'])
            self.assertEqual(challenge.name, 'Inspect the request')

    def test_instance_verifies_flag_and_cleans_up(self):
        upload, token = self.upload()
        container = self.docker.containers.create.return_value
        container.ports = {'8080/tcp': [{'HostPort': '41000'}]}
        container.exec_run.side_effect = lambda command: SimpleNamespace(
            exit_code=0,
            output=self.docker.containers.create.call_args.kwargs['environment']['FLAG'].encode() + b'\n',
        )
        response = self.client.post(f"{UPLOAD}/{upload['job_id']}/test", data={'csrf_token': token})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {'connection': 'http://localhost:41000', 'flag_verified': True})
        container.start.assert_called_once()
        container.exec_run.assert_called_once_with('printenv FLAG')
        container.stop.assert_called_once()
        container.remove.assert_called_once_with(force=True)
