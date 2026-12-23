import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


class ApplicationBackupDefaultTests(unittest.TestCase):
    def test_application_schedule_defaults_to_disabled(self):
        from services.backup_scheduler import BackupScheduler, Settings
        service = BackupScheduler.__new__(BackupScheduler)
        service.scheduler = MagicMock()
        service.scheduler.get_job.return_value = None
        with patch.object(Settings, 'get', return_value='disabled') as get:
            service._schedule_backups()
        get.assert_called_once_with('backup_frequency', 'disabled')
        service.scheduler.add_job.assert_not_called()

    def test_both_services_receive_disabled_hourly_default(self):
        import yaml
        services = yaml.safe_load((ROOT / 'docker-compose.yml').read_text())['services']
        for name in ('blackbox', 'backup'):
            with self.subTest(service=name):
                self.assertIn('HOURLY_BACKUPS_ENABLED=${HOURLY_BACKUPS_ENABLED:-false}',
                              services[name]['environment'])


@unittest.skipUnless(os.name == 'posix' and shutil.which('bash'), 'Linux shell test')
class BackupServiceStartupTests(unittest.TestCase):
    def run_startup(self, enabled):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            commands = work / 'commands'
            commands.mkdir()
            log = work / 'calls'
            for command in ('cron', 'crontab'):
                executable = commands / command
                executable.write_text('#!/bin/sh\nprintf "' + command + ':%s\\n" "$*" >> "$TEST_CALL_LOG"\n')
                executable.chmod(0o755)
            env = dict(os.environ, PATH=str(commands) + os.pathsep + os.environ['PATH'],
                       BACKUP_FOLDER=str(work / 'backups'), TEST_CALL_LOG=str(log))
            env.pop('HOURLY_BACKUPS_ENABLED', None)
            if enabled is not None:
                env['HOURLY_BACKUPS_ENABLED'] = enabled
            result = subprocess.run(['bash', str(ROOT / 'conf/backup/entrypoint.sh')],
                                    env=env, capture_output=True, text=True, timeout=10)
            calls = log.read_text().splitlines() if log.exists() else []
            backups = list((work / 'backups').glob('backup_hourly_*'))
            return result, calls, backups

    def test_unset_and_disabled_do_not_install_jobs_or_back_up_on_startup(self):
        for enabled in (None, 'false'):
            with self.subTest(enabled=enabled):
                result, calls, backups = self.run_startup(enabled)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('Automatic hourly backups are disabled', result.stdout)
                self.assertEqual(calls, ['crontab:-r', 'cron:-f'])
                self.assertEqual(backups, [])

    def test_invalid_opt_in_fails_without_installing_jobs(self):
        result, calls, backups = self.run_startup('invalid')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('must be true or false', result.stderr)
        self.assertEqual(calls, [])
        self.assertEqual(backups, [])
