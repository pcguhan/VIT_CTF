"""Regression tests for the deployment hardening (HTTPS, Docker API proxy, permissions,
backups, worker recycling and challenge container confinement)."""
import gzip
import json
import os
import re
import runpy
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import yaml
from docker.errors import NotFound

from tests.ui_fixture import app, seed
from models import db
from models.settings import DockerSettings
from services.container_manager import challenge_security_options, container_orchestrator

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CAPS = ['CHOWN', 'DAC_OVERRIDE', 'FOWNER', 'SETGID', 'SETUID', 'NET_BIND_SERVICE', 'KILL']


class AdminClientMixin:
    def setUp(self):
        seed()
        self.client = app.test_client()
        self.headers = {'X-CSRF-Token': 'hardening-test-token'}

    def login(self, *, admin):
        with self.client.session_transaction() as session:
            session['_user_id'] = '1:fixture-admin' if admin else '2:fixture-player'
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True
            session['_csrf_token'] = self.headers['X-CSRF-Token']

    def post(self, path, **kwargs):
        return self.client.post(path, headers=self.headers, **kwargs)


class ChallengeContainerConfinement(AdminClientMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(app.config, {'CHALLENGE_BIND_ADDRESS': '127.0.0.1'}))
        self.docker = self.enterContext(patch.object(container_orchestrator, 'docker_client', MagicMock()))
        self.enterContext(patch.object(container_orchestrator, '_ensure_docker_client', return_value=None))
        self.docker.images.get.return_value = SimpleNamespace(attrs={'Config': {'ExposedPorts': {'8000/tcp': {}}}})
        container = MagicMock(id='container-1', short_id='short-1')
        container.name = 'challenge-instance'
        self.docker.containers.run.return_value = container
        self.docker.containers.get.side_effect = NotFound('Container not found')
        with app.app_context():
            from models.challenge import Challenge
            challenge = db.session.get(Challenge, 1)
            challenge.docker_enabled = True
            challenge.docker_image = 'hardening-test/challenge:latest'
            db.session.add(DockerSettings(
                allowed_repositories='hardening-test/', max_containers_per_user=1,
                max_concurrent_containers=10, max_memory_mb=256, max_cpu_percent=50,
                port_range_start=30000, port_range_end=30000,
            ))
            db.session.commit()
        self.login(admin=False)

    def start_instance(self):
        response = self.post('/container/start', json={'challenge_id': 1})
        self.assertEqual(response.status_code, 200, response.json)
        return self.docker.containers.run.call_args.kwargs

    def test_instances_drop_capabilities_and_block_setuid_escalation(self):
        options = self.start_instance()
        self.assertEqual(options['cap_drop'], ['ALL'])
        self.assertEqual(options['cap_add'], DEFAULT_CAPS)
        self.assertNotIn('NET_RAW', options['cap_add'])
        self.assertEqual(options['security_opt'], ['no-new-privileges:true'])
        self.assertEqual(options['mem_limit'], '256m')
        self.assertEqual(options['memswap_limit'], '256m')
        # Unchanged behaviour from before the hardening.
        self.assertEqual(options['pids_limit'], 256)
        self.assertEqual(options['network'], 'cyberarena_challenges')
        self.assertEqual(options['ports'], {'8000/tcp': ('127.0.0.1', 30000)})

    def test_no_new_privileges_can_be_disabled_for_privesc_challenges(self):
        with patch.dict(app.config, CHALLENGE_NO_NEW_PRIVILEGES=False,
                        CHALLENGE_CAPABILITIES=['SETUID', 'SETGID']):
            options = self.start_instance()
        self.assertNotIn('security_opt', options)
        self.assertEqual(options['cap_add'], ['SETUID', 'SETGID'])
        self.assertEqual(options['cap_drop'], ['ALL'])

    def test_security_options_without_memory_limit_leave_swap_alone(self):
        options = challenge_security_options(app.config, SimpleNamespace(max_memory_mb=0))
        self.assertNotIn('memswap_limit', options)
        self.assertEqual(challenge_security_options(app.config)['cap_drop'], ['ALL'])

    def test_config_parses_capability_list(self):
        from config import Config
        self.assertEqual(Config.CHALLENGE_CAPABILITIES, DEFAULT_CAPS)
        self.assertTrue(Config.CHALLENGE_NO_NEW_PRIVILEGES)


class BackupRetention(AdminClientMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.login(admin=True)

    def touch(self, *names):
        for name in names:
            (self.folder / name).write_bytes(b'x')

    def test_scheduler_cleanup_removes_every_companion_file(self):
        from services.backup_scheduler import BackupScheduler
        for index in range(12):
            name = f'backup_auto_20260101_0000{index:02d}'
            self.touch(f'{name}.sql.gz', f'{name}.json', f'{name}_uploads.tar.gz', f'{name}_redis.rdb')
            os.utime(self.folder / f'{name}.sql.gz', (1_000 + index, 1_000 + index))
        BackupScheduler.__new__(BackupScheduler)._cleanup_old_backups(self.folder)
        remaining = sorted(path.name for path in self.folder.iterdir())
        self.assertEqual(len(remaining), 40)
        self.assertFalse(any(name.startswith('backup_auto_20260101_000000') for name in remaining))
        self.assertFalse(any(name.startswith('backup_auto_20260101_000001') for name in remaining))

    def test_admin_delete_removes_uploads_archive_and_redis_snapshot(self):
        name = 'backup_hourly_20260101_000000'
        self.touch(f'{name}.sql.gz', f'{name}.json', f'{name}_uploads.tar.gz', f'{name}_redis.rdb',
                   'backup_other.sql.gz')
        with patch('routes.admin.backup_paths.backup_dir', return_value=self.folder):
            response = self.post('/admin/backups/api/delete', json={'backup_name': name})
        self.assertTrue(response.json['success'])
        self.assertEqual([path.name for path in self.folder.iterdir()], ['backup_other.sql.gz'])


@unittest.skipUnless(shutil.which('bash') and shutil.which('gzip') and shutil.which('tar'),
                     'backup.sh needs bash, gzip and tar')
class HourlyBackupScript(AdminClientMixin, unittest.TestCase):
    """backup.sh output must be listed by Admin -> Backups and rotated."""

    def setUp(self):
        super().setUp()
        root = Path(self.enterContext(TemporaryDirectory()))
        self.backups, self.uploads, self.redis, shims = (root / name for name in
                                                         ('backups', 'uploads', 'redis', 'bin'))
        for folder in (self.backups, self.uploads, self.redis, shims):
            folder.mkdir()
        (self.uploads / 'logos').mkdir()
        (self.uploads / 'logos' / 'logo.png').write_bytes(b'png')
        self.write_shim(shims / 'mysqldump', 'echo "INSERT INTO users VALUES (1);"')
        self.write_shim(shims / 'redis-cli', f'echo redis > "{self.redis}/dump.rdb"; echo OK')
        self.env = {**os.environ, 'PATH': f'{shims}:{os.environ["PATH"]}',
                    'BACKUP_FOLDER': str(self.backups), 'UPLOADS_DIR': str(self.uploads),
                    'REDIS_DIR': str(self.redis), 'MAX_BACKUPS': '2', 'MAX_UPLOAD_ARCHIVES': '1'}
        self.login(admin=True)

    @staticmethod
    def write_shim(path, body):
        path.write_text(f'#!/bin/sh\n{body}\n')
        path.chmod(0o755)

    def run_backup(self):
        result = subprocess.run(['bash', str(ROOT / 'backup.sh')], env=self.env,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def names(self, pattern):
        return sorted(path.name for path in self.backups.glob(pattern))

    def test_output_matches_admin_layout_and_rotates(self):
        for stamp in ('20200101_000000', '20200101_010000'):
            for suffix in ('.sql.gz', '.json', '_redis.rdb', '_uploads.tar.gz'):
                (self.backups / f'backup_hourly_{stamp}{suffix}').write_bytes(b'old')
        self.run_backup()

        dumps = self.names('backup_hourly_*.sql.gz')
        self.assertEqual(len(dumps), 2)
        self.assertEqual(dumps[0], 'backup_hourly_20200101_010000.sql.gz')
        newest = dumps[1].removesuffix('.sql.gz')
        # The older retained SQL dump still needs its uploads; retention cannot discard them.
        self.assertEqual(self.names('backup_hourly_*_uploads.tar.gz'),
                         ['backup_hourly_20200101_010000_uploads.tar.gz', f'{newest}_uploads.tar.gz'])
        self.assertEqual(self.names('*.partial'), [])
        with gzip.open(self.backups / f'{newest}.sql.gz', 'rt') as dump:
            self.assertIn('INSERT INTO users', dump.read())
        mode = (self.backups / f'{newest}.sql.gz').stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)

        metadata = json.loads((self.backups / f'{newest}.json').read_text())
        self.assertEqual(metadata['backup_name'], newest)
        self.assertEqual(metadata['components'], {'database': True, 'uploads': True, 'redis': True})
        self.assertIsInstance(metadata['size_mb'], (int, float))

        with patch.dict(app.config, BACKUP_FOLDER=self.backups):
            response = self.client.get('/admin/backups/api/list')
        listed = [backup['backup_name'] for backup in response.json['backups']]
        self.assertIn(newest, listed)

    def test_unchanged_uploads_are_not_archived_again(self):
        self.run_backup()
        first = self.names('*_uploads.tar.gz')
        for dump in self.backups.glob('backup_hourly_*'):
            if not dump.name.endswith('_uploads.tar.gz'):
                dump.unlink()
        self.run_backup()
        self.assertEqual(self.names('*_uploads.tar.gz'), first)
        newest = self.names('backup_hourly_*.json')[-1]
        self.assertFalse(json.loads((self.backups / newest).read_text())['components']['uploads'])


class DeploymentConfiguration(unittest.TestCase):
    def setUp(self):
        self.compose = yaml.safe_load((ROOT / 'docker-compose.yml').read_text())
        self.services = self.compose['services']
        self.template = (ROOT / 'conf/nginx/templates/cyberarena.conf.template').read_text()

    def test_app_has_no_docker_socket_and_reaches_docker_through_the_proxy(self):
        app_service = self.services['blackbox']
        self.assertFalse(any('docker.sock' in volume for volume in app_service['volumes']))
        self.assertIn('DOCKER_HOST=tcp://docker-proxy:2375', app_service['environment'])
        self.assertIn('docker_api', app_service['networks'])
        self.assertTrue(self.compose['networks']['docker_api']['internal'])

        proxy = self.services['docker-proxy']
        self.assertEqual(list(proxy['networks']), ['docker_api'])
        self.assertIn('/var/run/docker.sock:/var/run/docker.sock:ro', proxy['volumes'])
        env = dict(item.split('=', 1) for item in proxy['environment'])
        for section in ('VOLUMES', 'SWARM', 'PLUGINS', 'SYSTEM', 'AUTH', 'SECRETS', 'COMMIT'):
            self.assertEqual(env[section], '0', section)
        for section in ('CONTAINERS', 'IMAGES', 'NETWORKS', 'BUILD', 'EXEC', 'POST'):
            self.assertEqual(env[section], '1', section)

    def test_app_port_is_loopback_by_default_and_prefix_is_not_trusted(self):
        app_service = self.services['blackbox']
        self.assertEqual(app_service['ports'], ['${APP_BIND_ADDRESS:-127.0.0.1}:8000:8000'])
        self.assertIn('PROXY_FIX_X_PREFIX=0', app_service['environment'])
        self.assertIn('CHALLENGE_BIND_ADDRESS=${CHALLENGE_BIND_ADDRESS:-0.0.0.0}', app_service['environment'])

    def test_nginx_overwrites_forwarded_headers_in_every_proxied_location(self):
        snippet = (ROOT / 'conf/nginx/snippets/proxy.conf').read_text()
        self.assertIn('proxy_set_header X-Forwarded-For $remote_addr;', snippet)
        self.assertIn('proxy_set_header X-Forwarded-Host $host;', snippet)
        self.assertIn('proxy_set_header X-Forwarded-Prefix "";', snippet)
        self.assertNotIn('$proxy_add_x_forwarded_for', self.template)
        for block in re.findall(r'location [^{]*\{[^}]*\}', self.template):
            if 'proxy_pass' in block:
                self.assertIn('include /etc/nginx/snippets/proxy.conf;', block, block)
            if 'add_header' in block:
                self.assertIn('security-headers.conf', block, block)

    def test_https_only_with_unknown_names_rejected(self):
        self.assertIn('return 301 https://${DOMAIN}$request_uri;', self.template)
        self.assertIn('ssl_reject_handshake on;', self.template)
        self.assertIn('server_name ${DOMAIN};', self.template)
        conf = (ROOT / 'conf/nginx/nginx.conf').read_text()
        self.assertIn('ssl_protocols TLSv1.2 TLSv1.3;', conf)
        self.assertIn('server_tokens off;', conf)

    def test_static_cache_is_one_hour_not_immutable(self):
        static = re.search(r'location /static/ \{[^}]*\}', self.template).group(0)
        self.assertIn('max-age=3600', static)
        self.assertNotIn('immutable', static)
        self.assertNotIn('expires 30d', static)

    def test_gunicorn_keeps_its_worker_and_files_private(self):
        settings = runpy.run_path(str(ROOT / 'gunicorn.conf.py'))
        self.assertEqual(settings['umask'], 0o027)
        self.assertEqual(settings['max_requests'], 0)
        entrypoint = (ROOT / 'docker-entrypoint.sh').read_text()
        self.assertNotIn('--max-requests', entrypoint)
        self.assertIn('umask 027', entrypoint)
        self.assertNotIn('777', (ROOT / 'Dockerfile').read_text())


if __name__ == '__main__':
    unittest.main()
