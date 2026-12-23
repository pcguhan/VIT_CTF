"""Read-only HTTP, public-asset and service-configuration checks on the local stack."""
import re
import requests
import docker


def run():
    requests.packages.urllib3.disable_warnings()
    session = requests.Session()
    session.trust_env = False
    response = session.get('http://127.0.0.1:8000/health', timeout=10)
    assert response.status_code == 200 and response.json()['status'] == 'healthy'
    response = session.get('http://localhost/', allow_redirects=False, timeout=10)
    assert response.status_code == 301 and response.headers['Location'].startswith('https://localhost/')
    response = session.get('https://localhost/', verify=False, timeout=10)
    assert response.status_code == 200
    source = response.text
    assert response.headers['X-Frame-Options'] == 'DENY'
    for path in re.findall(r'(?:src|href)="(/arena-assets/assets/[^"]+)"', source):
        asset = session.get('https://localhost' + path, verify=False, timeout=10)
        assert asset.status_code == 200, path
        assert 'immutable' in asset.headers.get('Cache-Control', '')
    static = session.get('https://localhost/static/css/terminal.css', verify=False, timeout=10)
    assert static.status_code == 200 and 'max-age=3600' in static.headers.get('Cache-Control', '')
    for path in ('/.env', '/static/.env', '/static/SOLUTION.md'):
        assert session.get('https://localhost' + path, verify=False, timeout=10).status_code == 404
    for path in ('/api/profile', '/api/notifications'):
        denied = session.get('https://localhost' + path, headers={'Accept': 'application/json'},
                             verify=False, allow_redirects=False, timeout=10)
        assert denied.status_code == 401, (path, denied.status_code)
    oversized = session.post('https://localhost/logout', data={'field': 'x' * (1024 * 1024 + 1)},
                             verify=False, allow_redirects=False, timeout=10)
    assert oversized.status_code == 413
    client = docker.from_env()
    for name in ('blackbox-ctf', 'blackbox-nginx', 'blackbox-db', 'blackbox-cache', 'blackbox-backup', 'blackbox-docker-proxy'):
        container = client.containers.get(name)
        assert container.status == 'running', name
        options = container.attrs['HostConfig']['LogConfig']['Config']
        assert options.get('max-size') == '20m' and options.get('max-file') == '5', name
    assert client.containers.get('blackbox-backup').attrs['State']['Health']['Status'] == 'healthy'
    client.close()
    session.close()
    print('PASS: real MariaDB/Redis health, HTTPS redirect, assets/caching, denied files/APIs, 413, service log caps and backup health')


if __name__ == '__main__':
    run()
