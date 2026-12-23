"""Run inside the app container; checks its filtered Docker API and launch options."""
import uuid
from pathlib import Path
from types import SimpleNamespace
import docker
from config import Config
from services.container_manager import CHALLENGE_NETWORK, challenge_security_options, ensure_challenge_network


def run():
    assert not Path('/var/run/docker.sock').exists()
    status = Path('/proc/self/status').read_text()
    assert 'NoNewPrivs:\t1' in status
    assert int(next(line.split()[1] for line in status.splitlines() if line.startswith('CapEff:')), 16) == 0
    client = docker.from_env()
    for forbidden in (client.volumes.list, lambda: client.api.df()):
        try:
            forbidden()
        except docker.errors.APIError as error:
            assert error.status_code == 403
        else:
            raise AssertionError('A forbidden Docker endpoint was accepted')
    client.images.pull('alpine', tag='3.20')
    ensure_challenge_network(client)
    settings = SimpleNamespace(max_memory_mb=128)
    config = {key: getattr(Config, key) for key in ('CHALLENGE_CAPABILITIES', 'CHALLENGE_NO_NEW_PRIVILEGES')}
    container = client.containers.run('alpine:3.20', ['sleep', '30'], detach=True,
        name='cyberarena-verify-proxy-' + uuid.uuid4().hex[:12], network=CHALLENGE_NETWORK,
        pids_limit=256, mem_limit='128m', **challenge_security_options(config, settings))
    try:
        process = container.exec_run(['cat', '/proc/1/status']).output.decode()
        assert 'NoNewPrivs:\t1' in process
        capabilities = int(next(line.split()[1] for line in process.splitlines() if line.startswith('CapEff:')), 16)
        assert not capabilities & (1 << 13) and not capabilities & (1 << 27)
        options = container.attrs['HostConfig']
        assert options['Memory'] == options['MemorySwap'] == 128 * 1024 ** 2
        assert options['LogConfig']['Config'] == {'max-size': '1m', 'max-file': '2'}
        assert container.exec_run(['wget', '-T', '3', '-qO-', 'http://1.1.1.1']).exit_code != 0
    finally:
        container.remove(force=True)
        client.close()
    print('PASS: app confinement, filtered Docker API, dedicated lab network, memory/swap/PID/capability/log restrictions and blocked egress')


if __name__ == '__main__':
    run()
