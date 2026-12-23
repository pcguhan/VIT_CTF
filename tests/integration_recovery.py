"""Restore rehearsal in a UUID-named database and volumes; never restores the app DB."""
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import docker
from dotenv import dotenv_values


def run():
    settings = {**dotenv_values(Path(__file__).resolve().parents[1] / '.env'), **os.environ}
    root_password = settings['MYSQL_ROOT_PASSWORD']
    client = docker.from_env()
    database = client.containers.get('blackbox-db')
    network = next(name for name in database.attrs['NetworkSettings']['Networks'] if name.endswith('_internal'))
    token = uuid.uuid4().hex[:12]
    db_name = 'cyberarena_verify_' + token
    prefix = 'cyberarena-verify-' + token
    volumes, cache = [], None

    def run_container(*args, **kwargs):
        kwargs['log_config'] = docker.types.LogConfig(type='json-file', config={'max-size': '1m', 'max-file': '2'})
        detached = kwargs.pop('detach', False)
        kwargs.pop('remove', None)
        container = client.containers.run(*args, detach=True, **kwargs)
        if detached:
            return container
        try:
            status = container.wait(timeout=120)['StatusCode']
            output = container.logs()
            assert status == 0, output.decode()
            return output
        finally:
            container.remove(force=True, v=True)

    def sql(statement):
        result = database.exec_run(['mariadb', '-uroot', '-N', '-B', '-e', statement],
                                   environment={'MYSQL_PWD': root_password})
        assert result.exit_code == 0, result.output.decode()
        return result.output.decode().strip()

    try:
        sql(f'CREATE DATABASE {db_name}; CREATE TABLE {db_name}.marker (value VARCHAR(100)); '
            f"INSERT INTO {db_name}.marker VALUES ('original');")
        backups = client.volumes.create(prefix + '-backups', labels={'cyberarena.verification': token})
        volumes.append(backups)
        uploads = client.volumes.create(prefix + '-uploads', labels={'cyberarena.verification': token})
        volumes.append(uploads)
        cache = run_container('redis:7-alpine', name=prefix + '-cache', network=network, detach=True)
        cache.exec_run(['redis-cli', 'SET', 'auth:session:fixture', 'old-session'])
        mounts = {backups.name: {'bind': '/var/backups/cyberarena', 'mode': 'rw'},
                  uploads.name: {'bind': '/var/uploads', 'mode': 'rw'}}

        def file_value(value=None):
            script = ("from pathlib import Path; p=Path('/var/uploads/marker'); "
                      + (f'p.write_text({value!r})' if value is not None else 'print(p.read_text())'))
            output = run_container('ctfsite-blackbox', entrypoint='python', command=['-c', script],
                                            user='0', volumes=mounts, remove=True)
            return (output or b'').decode().strip()

        file_value('original-file')
        environment = dict(DB_HOST='db', DATABASE_USER='root', DATABASE_PASSWORD=root_password,
            MYSQL_ROOT_PASSWORD=root_password, DATABASE_NAME=db_name, MIN_FREE_MB='1',
            MAX_BACKUPS='2', MAX_UPLOAD_ARCHIVES='1', REDIS_HOST=cache.name,
            FORCE_RESTORE='1', RESET_REDIS_ON_RESTORE='1')
        output = run_container('ctfsite-backup', entrypoint='/bin/bash',
            command=['/usr/local/bin/backup.sh'], environment=environment, network=network,
            volumes=mounts, remove=True).decode()
        assert 'Backup completed successfully:' in output
        name = output.split('Backup completed successfully: ')[1].splitlines()[0]
        sql(f"UPDATE {db_name}.marker SET value='changed';")
        file_value('changed-file')
        run_container('ctfsite-backup', entrypoint='/bin/bash',
            command=['/usr/local/bin/restore.sh', name], environment=environment,
            network=network, volumes=mounts, remove=True)
        assert sql(f'SELECT value FROM {db_name}.marker') == 'original'
        assert file_value() == 'original-file'
        assert cache.exec_run(['redis-cli', 'GET', 'auth:session:fixture']).output.strip() == b''
        print('PASS: isolated real MariaDB + uploads restore and session/cache invalidation')
    finally:
        # The generated name is the only database this test is allowed to delete.
        assert db_name.startswith('cyberarena_verify_') and db_name.endswith(token)
        sql(f'DROP DATABASE IF EXISTS {db_name}')
        if cache is not None:
            cache.remove(force=True, v=True)
        for volume in reversed(volumes):
            assert volume.name.startswith(prefix)
            volume.remove()
        client.close()


if __name__ == '__main__':
    run()
