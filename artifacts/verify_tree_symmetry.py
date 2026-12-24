"""Small layout smoke check against the disposable preview on port 5058."""
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

OUT = Path(__file__).parent / 'ui'
BASE = 'http://127.0.0.1:5058'
labs = [dict(id=i, name=f'{name} 1', category='Web', description='Inspect the supplied lab environment.',
             points=100, solves=2, solved=False, author='CyberArena')
        for i, name in enumerate(['Authentication', 'IDOR', 'Path Traversal', 'SSRF', 'XSS'], 1)]
labs.append(dict(id=6, name='Local investigation', category='Local', description='Explore the supplied files.',
                 points=100, solves=0, solved=False))

with sync_playwright() as p:
    browser = p.chromium.launch(channel='msedge', headless=True)
    for width, mode in [(1440, 'dark'), (1440, 'light'), (768, 'dark'), (390, 'light'), (320, 'dark')]:
        context = browser.new_context(viewport={'width': width, 'height': 1000}, reduced_motion='reduce')
        context.add_init_script(f"localStorage.setItem('ca-mode', '{mode}')")
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('**/labs/api/catalog', lambda route: route.fulfill(json={'challenges': labs, 'status': 'running'}))
        page.goto(BASE + '/_preview/as/preview-player?next=/labs/', wait_until='networkidle')
        page.get_by_role('button', name='Web labs', exact=True).click()
        expect(page.locator('[data-map-topic]')).to_have_count(5)
        page.wait_for_timeout(150)
        geometry = page.evaluate('''() => {
          const box = selector => { const b = document.querySelector(selector).getBoundingClientRect();
            return {x: b.x, right: b.right, y: b.y, width: b.width, center: b.x + b.width / 2}; };
          return {hub: box('.lab-map-hub'), web: box('[data-map-node="web"]'),
            local: box('[data-map-node="local"]'), topics: box('.lab-map-topics'),
            last: box('.lab-map-topic-track:last-child')};
        }''')
        assert abs((geometry['web']['center'] + geometry['local']['center']) / 2 - geometry['hub']['center']) < 1
        assert abs(geometry['web']['width'] - geometry['local']['width']) < 1
        if width > 600:
            assert abs(geometry['last']['x'] - geometry['topics']['x']) < 1
            assert abs(geometry['last']['center'] - geometry['web']['center']) < 1
        else:
            assert abs(geometry['last']['width'] - geometry['topics']['width']) < 1
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert page.locator('.lab-map-connectors path').count() == 7
        page.screenshot(path=str(OUT / f'tree-balanced-{width}-{mode}.png'), full_page=True)
        for name in ('Authentication', 'IDOR'):
            page.get_by_role('button', name=name, exact=True).click()
            expect(page.locator('#lab-map-results')).to_be_visible()
            expect(page.locator('.ca-challenge-card')).to_have_count(1)
            page.wait_for_timeout(100)
            page.get_by_role('button', name='Back to types', exact=True).click()
        page.get_by_role('button', name='Local labs', exact=True).click()
        expect(page.locator('#lab-map-results')).to_be_visible()
        expect(page.locator('.ca-challenge-card')).to_have_count(1)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert not errors, errors
        context.close()
        print(f'PASS {width}px {mode}: mirrored branches, left-aligned odd topic, selections, no overflow/errors', flush=True)
    browser.close()
