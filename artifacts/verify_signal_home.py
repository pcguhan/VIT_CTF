"""Check the public animated homepage without real sign-in or event writes."""
import json
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / 'frontend/dist/index.html').read_text(encoding='utf-8')
OUT = ROOT / 'artifacts/ui'
OUT.mkdir(exist_ok=True)

with sync_playwright() as p:
    browser = p.chromium.launch(channel='msedge', headless=True)
    errors = []
    for width in (1440, 768, 390, 320):
        for mode in ('dark', 'light'):
            context = browser.new_context(viewport={'width': width, 'height': 960}, reduced_motion='reduce')
            context.add_init_script(f"localStorage.setItem('ca-mode', '{mode}')")
            def route_request(route):
                path = urlparse(route.request.url).path
                if path == '/':
                    route.fulfill(content_type='text/html', body=HTML)
                elif path == '/api/session':
                    route.fulfill(json={'user': None, 'event': {'name': 'CyberArena', 'theme': 'navy', 'font': 'inter'}})
                else:
                    route.continue_()
            context.route('**/*', route_request)
            page = context.new_page()
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto('http://127.0.0.1:5053/', wait_until='domcontentloaded')
            expect(page.get_by_role('heading', name='Pentesting labs.', exact=True)).to_be_visible()
            expect(page.locator('.landing-signal-field')).to_be_visible()
            expect(page.locator('.lab-preview, .landing-method, .landing-field-notes')).to_have_count(0)
            expect(page.get_by_role('button', name='Animation disabled by reduced motion preference')).to_be_disabled()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (width, mode)
            assert page.locator('#landing-title').evaluate('(heading) => heading.scrollWidth <= heading.clientWidth'), (width, mode, 'title clipped')
            canvas = page.locator('canvas')
            before = canvas.evaluate('(c) => c.toDataURL()')
            page.wait_for_timeout(160)
            assert before == canvas.evaluate('(c) => c.toDataURL()'), 'Reduced motion must be still.'
            page.screenshot(path=str(OUT / f'signal-home-{width}-{mode}.png'), full_page=True)
            page.emulate_media(reduced_motion='no-preference')
            expect(page.locator('.ca-landing')).to_have_attribute('data-motion', 'running')
            page.wait_for_timeout(100)
            before = canvas.evaluate('(c) => c.toDataURL()')
            page.wait_for_timeout(180)
            assert before != canvas.evaluate('(c) => c.toDataURL()'), 'Canvas should animate.'
            page.get_by_role('button', name='Pause animation').click()
            expect(page.locator('.ca-landing')).to_have_attribute('data-motion', 'paused')
            before = canvas.evaluate('(c) => c.toDataURL()')
            page.wait_for_timeout(160)
            assert before == canvas.evaluate('(c) => c.toDataURL()'), 'Pause must freeze the canvas.'
            word = page.locator('.landing-changing').inner_text()
            page.get_by_role('button', name='Resume animation').click()
            expect(page.locator('.landing-changing')).not_to_have_text(word, timeout=5000)
            page.get_by_role('button', name='Pause animation').click()
            page.get_by_role('button', name=f'Switch to {"light" if mode == "dark" else "dark"} mode').click()
            expect(page.locator('html')).to_have_attribute('data-mode', 'light' if mode == 'dark' else 'dark')
            expect(page.get_by_role('link', name='Enter the arena')).to_have_attribute('href', '/login')
            expect(page.get_by_role('link', name='Read the guide')).to_have_attribute('href', '/guide')
            context.close()
    assert not errors, errors
    browser.close()
print('PASS: eight viewport/theme combinations; animated canvas and text, pause/resume, reduced motion, theme switching, links and no horizontal overflow.')
