"""Real-engine isolation check; creates and removes only UUID-labelled probe containers."""
import sys
import os
import time
import uuid
from pathlib import Path
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import docker
from services.container_manager import CHALLENGE_NETWORK, CHALLENGE_NETWORK_OPTIONS


def run():
    client = docker.from_env()
    network = client.networks.get(CHALLENGE_NETWORK)
    assert all(network.attrs['Options'].get(key) == value for key, value in CHALLENGE_NETWORK_OPTIONS.items())
    probes = []
    token = uuid.uuid4().hex[:12]

    def start(role, **kwargs):
        container = client.containers.run(os.environ.get('CYBERARENA_TEST_IMAGE', 'ctfsite-blackbox'), name=f'cyberarena-verify-{token}-{role}',
            entrypoint=kwargs.pop('entrypoint', '/bin/sh'), user='0', detach=True, labels={'cyberarena.verification': token},
            log_config=docker.types.LogConfig(type='json-file', config={'max-size': '1m', 'max-file': '2'}),
            command=kwargs.pop('command', ['-c', 'mkdir -p /tmp/www; echo firewall-probe >/tmp/www/index.html; exec python -m http.server 8080 --directory /tmp/www']),
            **kwargs)
        probes.append(container)
        return container

    def fetch(container, url):
        return container.exec_run(['python', '-c',
            'import sys; from urllib.request import urlopen; print(urlopen(sys.argv[1], timeout=3).read().decode())', url])

    try:
        canary = start('host', network_mode='host', entrypoint='python', command=['-u', '-c',
            'from http.server import HTTPServer, SimpleHTTPRequestHandler; server=HTTPServer(("0.0.0.0",0),SimpleHTTPRequestHandler); print(server.server_port,flush=True); server.serve_forever()'])

        lab = start('lab', network=CHALLENGE_NETWORK, ports={'8080/tcp': ('127.0.0.1', None)})
        sibling = start('sibling', network=CHALLENGE_NETWORK)
        for container in probes:
            for attempt in range(20):
                container.reload()
                if container.status != 'running':
                    raise AssertionError(container.logs().decode())
                if container in (sibling, canary) or '8080/tcp' in container.ports:
                    break
                time.sleep(.25)
        port = lab.ports['8080/tcp'][0]['HostPort']
        for attempt in range(20):
            try:
                with urlopen(f'http://127.0.0.1:{port}', timeout=2) as response:
                    assert response.read().strip() == b'firewall-probe'
                break
            except OSError:
                if attempt == 19:
                    raise
                time.sleep(.25)
        print('PASS: participant inbound connection and replies remain available')
        gateway = network.attrs['IPAM']['Config'][0]['Gateway']
        canary_port = canary.logs().decode().splitlines()[0]
        # A control container can reach this live host service; the lab must not.
        control = fetch(canary, f'http://{gateway}:{canary_port}')
        assert control.exit_code == 0, control.output
        denied = fetch(lab, f'http://{gateway}:{canary_port}')
        assert denied.exit_code != 0, 'Lab reached a host service'
        print('PASS: new lab-to-host connections blocked against a reachable control service')
        peer_ip = sibling.attrs['NetworkSettings']['Networks'][CHALLENGE_NETWORK]['IPAddress']
        assert fetch(lab, f'http://{peer_ip}:8080').exit_code != 0
        print('PASS: sibling lab connections blocked')
        assert fetch(lab, 'http://1.1.1.1').exit_code != 0
        print('PASS: new outbound internet connections blocked')
    finally:
        for container in reversed(probes):
            container.remove(force=True)
        client.close()


if __name__ == '__main__':
    run()
