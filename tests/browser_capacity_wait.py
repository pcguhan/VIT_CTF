"""Verify capacity retries, cancellation, navigation cleanup and uncertain responses."""
import mimetypes
import os
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / 'frontend/dist'
LAB = dict(id=1, name='Capacity fixture', description='Disposable fixture', category='Web',
           difficulty='easy', points=100, docker_enabled=True)


def run():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get('PLAYWRIGHT_CHANNEL', 'msedge'), headless=True)
        for width in (390, 1280):
            context = browser.new_context(viewport={'width': width, 'height': 900})
            attempts, containers, errors = [], [], []
            scenario = ['retry']

            def route_request(route):
                path = urlparse(route.request.url).path
                if path == '/api/session':
                    route.fulfill(json={'user': {'id': 1, 'first_name': 'Test'}, 'event': {'name': 'Test'}, 'csrf_token': 'fixture'})
                elif path == '/labs/api/catalog':
                    route.fulfill(json={'challenges': [LAB], 'status': 'running'})
                elif path == '/api/profile':
                    route.fulfill(json={'solves': [], 'total_score': 0})
                elif path == '/container/my-containers':
                    route.fulfill(json={'containers': containers})
                elif path == '/container/start':
                    attempts.append(path)
                    if scenario[0] == 'uncertain' or (scenario[0] == 'retry' and len(attempts) > 1):
                        containers[:] = [dict(challenge_id=1, status='running', connection_info='http://fixture.test')]
                        if scenario[0] == 'uncertain':
                            route.abort()
                        else:
                            route.fulfill(json={'success': True, 'container': containers[0]})
                    else:
                        route.fulfill(status=400, json={'success': False, 'error': 'Capacity full', 'retry_after': 1})
                elif path == '/container/status':
                    route.fulfill(json={'success': True, 'status': 'running', 'container': containers[0]})
                elif path == '/labs/1/api':
                    route.fulfill(json={'challenge': LAB, 'files': [], 'images': [], 'hints': []})
                elif path.startswith('/arena-assets/'):
                    file = DIST / path.removeprefix('/arena-assets/')
                    if file.is_file():
                        route.fulfill(path=str(file), content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
                    else:
                        route.fulfill(status=404)
                elif path.startswith('/static/'):
                    file = ROOT / path.lstrip('/')
                    route.fulfill(path=str(file)) if file.is_file() else route.fulfill(status=404)
                elif path in ('/labs/1', '/guide'):
                    route.fulfill(path=str(DIST / 'index.html'), content_type='text/html')
                else:
                    route.fulfill(json={})

            context.route('**/*', route_request)
            page = context.new_page()
            page.on('pageerror', lambda error: errors.append(str(error)))

            def open_scenario(name):
                scenario[0] = name
                attempts.clear()
                containers.clear()
                page.goto('http://capacity.test/labs/1')
                page.get_by_role('button', name='Start instance', exact=True).click()

            open_scenario('retry')
            expect(page.get_by_role('button', name='Stop waiting', exact=True)).to_be_visible()
            expect(page.get_by_role('button', name='Restart instance', exact=True)).to_be_visible(timeout=6000)
            assert len(attempts) == 2

            open_scenario('cancel')
            page.get_by_role('button', name='Stop waiting', exact=True).click()
            expect(page.get_by_role('button', name='Start instance', exact=True)).to_be_enabled()
            page.wait_for_timeout(2200)
            assert len(attempts) == 1

            open_scenario('cancel')
            expect(page.get_by_role('button', name='Stop waiting', exact=True)).to_be_visible()
            if width < 768:
                page.get_by_role('button', name='Main navigation', exact=True).click()
            page.get_by_role('navigation', name='Main navigation', exact=True).get_by_role('link', name='Guide', exact=True).click()
            expect(page).to_have_url('http://capacity.test/guide')
            page.wait_for_timeout(2200)
            assert len(attempts) == 1

            open_scenario('uncertain')
            expect(page.get_by_role('button', name='Restart instance', exact=True)).to_be_visible()
            assert len(attempts) == 1
            assert not errors, errors
            print(f'PASS {width}px: capacity retry, cancel, navigation cleanup and uncertain response')
            context.close()
        browser.close()


if __name__ == '__main__':
    run()
