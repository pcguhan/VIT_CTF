"""Participant stop controls; mocked APIs ensure no real instances are stopped.

Run after `npm run build` in frontend: python tests/browser_hold_stop.py
"""
import mimetypes
import os
import re
from pathlib import Path
from urllib.parse import urlparse

from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / 'frontend/dist'
OUT = ROOT / 'artifacts/ui'
LABS = [dict(id=i, name=f'Test lab {i}', category='Web', difficulty='easy',
             points=100, description='Fixture lab', docker_enabled=True) for i in (1, 2)]


def run():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get('PLAYWRIGHT_CHANNEL', 'msedge'), headless=True)
        for width, mode in ((width, mode) for width in (1440, 768, 390, 320) for mode in ('dark', 'light')):
            context = browser.new_context(viewport={'width': width, 'height': 960},
                                          has_touch=True, is_mobile=width < 768)
            context.add_init_script(f"localStorage.setItem('ca-mode', '{mode}')")
            errors, stops, dialogs = [], [], []
            containers = []
            pending_stops = []
            defer_stops = False

            def reset():
                stops.clear()
                containers[:] = [dict(challenge_id=i, status='running', connection_info='http://fixture.test') for i in (1, 2)]

            def route_request(route):
                path = urlparse(route.request.url).path
                if path == '/api/session':
                    route.fulfill(json={'user': {'id': 1, 'first_name': 'Test', 'is_admin': False},
                                        'event': {'name': 'Test', 'theme': 'navy'}, 'csrf_token': 'fixture'})
                elif path == '/labs/api/catalog':
                    route.fulfill(json={'challenges': LABS, 'status': 'running'})
                elif path == '/api/profile':
                    route.fulfill(json={'solves': [], 'total_score': 0})
                elif path == '/container/my-containers':
                    route.fulfill(json={'containers': containers})
                elif path == '/container/status':
                    route.fulfill(json={'success': True, 'status': 'running', 'container': containers[0]})
                elif path == '/container/stop':
                    lab_id = route.request.post_data_json['challenge_id']
                    stops.append(lab_id)
                    containers[:] = [item for item in containers if item['challenge_id'] != lab_id]
                    if defer_stops:
                        pending_stops.append(route)
                    else:
                        route.fulfill(json={'success': True})
                elif path == '/labs/1/api':
                    route.fulfill(json={'challenge': LABS[0], 'files': [], 'images': [], 'hints': []})
                elif path.startswith('/arena-assets/') or path.startswith('/static/'):
                    file = (DIST / path.removeprefix('/arena-assets/')) if path.startswith('/arena-assets/') else ROOT / path.lstrip('/')
                    if file.is_file():
                        route.fulfill(path=str(file), content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
                    else:
                        route.fulfill(status=404, body='')
                elif path == '/legacy':
                    env = Environment(loader=FileSystemLoader(ROOT / 'templates'), autoescape=select_autoescape())
                    panel = env.get_template('components/container_panel.html').render(
                        challenge={'id': 1}, url_for=lambda endpoint, filename: '/static/' + filename)
                    route.fulfill(content_type='text/html', body=f'<html data-mode="{mode}"><head>'
                                  '<link rel="stylesheet" href="/static/css/terminal.css">'
                                  '<script>window.fetchWithCSRF = fetch;</script></head><body>' + panel + '</body></html>')
                elif path in ('/labs/', '/labs/1'):
                    route.fulfill(path=str(DIST / 'index.html'), content_type='text/html')
                else:
                    route.fulfill(json={})

            context.route('**/*', route_request)
            page = context.new_page()
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('dialog', lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))

            def open_page(path='/labs/'):
                reset()
                page.goto('http://hold.test' + path)
                if path == '/labs/':
                    page.get_by_role('button', name='Web labs', exact=True).click()
                    page.get_by_role('button', name='Test lab', exact=True).click()
                button = page.locator('.ca-stop-button').first
                expect(button).to_be_visible()
                page.wait_for_timeout(100)
                color = button.evaluate('b => getComputedStyle(b).backgroundColor')
                assert color == ('rgb(91, 143, 214)' if mode == 'dark' else 'rgb(10, 26, 51)'), color
                return button

            def check_single_line(button, selector):
                metrics = button.evaluate('''(button, selector) => {
                    const label = button.querySelector(selector);
                    const range = document.createRange();
                    range.selectNodeContents(label);
                    const text = range.getBoundingClientRect();
                    const bounds = button.getBoundingClientRect();
                    return { lines: range.getClientRects().length,
                        fits: text.left >= bounds.left && text.right <= bounds.right &&
                              text.top >= bounds.top && text.bottom <= bounds.bottom,
                        button: { width: bounds.width, height: bounds.height },
                        text: { width: text.width, height: text.height } };
                }''', selector)
                assert metrics['lines'] == 1 and metrics['fits'], (width, mode, selector, metrics)

            # Check actual text bounds, including pending requests, at desktop/tablet/mobile sizes.
            button = open_page()
            expect(page.locator('.ca-challenge-card-status').get_by_text(re.compile(r'^(Running|Not started)$'))).to_have_count(0)
            open_width = page.locator('.ca-challenge-card-footer > .ca-button').first.bounding_box()['width']
            assert button.bounding_box()['width'] > open_width
            button.hover()
            page.mouse.down()
            expect(button).to_have_attribute('data-holding', 'true')
            check_single_line(button, '.ca-hold-hint')
            OUT.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(OUT / f'hold-confirm-{width}-{mode}.png'), full_page=True)
            page.mouse.up()
            assert not stops, 'Releasing after inspecting the hold label must cancel'

            defer_stops = True
            button.hover()
            page.mouse.down()
            page.wait_for_timeout(1400)
            page.mouse.up()
            expect(button).to_have_attribute('aria-busy', 'true')
            expect(button).to_be_disabled()
            check_single_line(button, '.ca-stop-action')
            assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth'), (width, mode, 'overflow')
            page.screenshot(path=str(OUT / f'stopping-{width}-{mode}.png'), full_page=True)
            assert stops == [1] and len(pending_stops) == 1
            pending_stops.pop().fulfill(json={'success': True})
            defer_stops = False

            if (width, mode) not in ((1440, 'dark'), (390, 'light')):
                assert not errors and not dialogs, (errors, dialogs)
                print(f'PASS {width}px {mode}: single-line hold/stopping labels, width match, disabled pending state, no overflow/errors', flush=True)
                context.close()
                continue

            button = open_page()
            button.click()
            page.wait_for_timeout(1300)
            assert not stops, 'A click bypassed confirmation'
            button.focus()
            page.keyboard.down(' ')
            page.wait_for_timeout(150)
            page.keyboard.up(' ')
            page.wait_for_timeout(1300)
            assert not stops and not dialogs, 'Early keyboard release must cancel'
            button.hover()
            page.mouse.down()
            expect(button).to_have_attribute('data-holding', 'true')
            page.mouse.move(0, 0)
            page.wait_for_timeout(1300)
            page.mouse.up()
            assert not stops, 'Moving outside must cancel'

            for key in (' ', 'Enter'):
                button = open_page()
                button.focus()
                page.keyboard.down(key)
                page.wait_for_timeout(1400)
                page.keyboard.up(key)
                assert stops == [1], (key, stops)
                assert not dialogs, dialogs

            # Bulk confirmation and detail confirmation must use the same behavior.
            for path, selector, expected in (
                ('/labs/', '.challenges-instance-actions .ca-stop-button', [1, 2]),
                ('/labs/1', '.ca-stop-button', [1]),
                ('/legacy', '.ca-stop-button', [1]),
            ):
                open_page(path)
                button = page.locator(selector)
                expect(button).to_be_enabled()
                button.click()
                assert not stops
                button.hover()
                page.mouse.down()
                expect(button).to_have_attribute('data-holding', 'true')
                page.wait_for_timeout(1400)
                page.mouse.up()
                assert sorted(stops) == expected, (path, stops)

            # Native touch cancellation and completion on the lab detail control.
            button = open_page('/labs/1')
            button.scroll_into_view_if_needed()
            bounds = button.bounding_box()
            point = {'x': bounds['x'] + bounds['width'] / 2, 'y': bounds['y'] + bounds['height'] / 2}
            cdp = context.new_cdp_session(page)
            for complete in (False, True):
                cdp.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [point]})
                page.wait_for_timeout(1400 if complete else 100)
                cdp.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
                if not complete:
                    page.wait_for_timeout(1300)
                    assert not stops
            assert stops == [1], stops
            assert not errors, errors
            assert not dialogs, dialogs
            print(f'PASS {width}px {mode}: single-line labels, card/bulk/detail/legacy, keyboard, touch, cancellation, colors, no overflow/errors', flush=True)
            context.close()
        browser.close()


if __name__ == '__main__':
    run()
