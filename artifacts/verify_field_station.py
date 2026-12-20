"""Read-only layout checks against the disposable UI fixture on port 5054."""
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

BASE = 'http://127.0.0.1:5054'
OUT = Path(__file__).resolve().parent / 'ui'
OUT.mkdir(exist_ok=True)
labs = [
    dict(id=1, name='Header hunt', category='Web', description='Read the supplied response and follow the brief.', points=100, solves=3, solved=False, difficulty='easy', docker_enabled=False),
    dict(id=2, name='Packet notes', category='Local', description='Explore the supplied lab environment.', points=200, solves=8, solved=False, difficulty='medium', has_files=True),
    dict(id=3, name='Access log', category='Web', description='Investigate the provided request log.', points=50, solves=1, solved=False, difficulty='easy'),
]
rows = [dict(id=i, rank=rank, public_name=name, score=score, solves=solves, first_bloods=0)
        for i, rank, name, score, solves in [(3, 1, 'Alex Morgan', 350, 3), (2, 2, 'Preview Player', 200, 2), (4, 3, 'Sam Rivera', 150, 1)]]

with sync_playwright() as p:
    browser = p.chromium.launch(channel='msedge', headless=True)
    errors = []
    for width in (1440, 768, 390, 320):
        for mode in ('dark', 'light'):
            context = browser.new_context(viewport={'width': width, 'height': 960}, reduced_motion='reduce')
            context.add_init_script(f"localStorage.setItem('ca-mode', '{mode}')")
            page = context.new_page()
            page.on('pageerror', lambda error: errors.append(str(error)))

            def check_layout(name):
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (name, width, mode, 'overflow')
                page.screenshot(path=str(OUT / f'field-station-{name}-{width}-{mode}.png'), full_page=width == 1440)

            page.goto(BASE, wait_until='domcontentloaded')
            expect(page.get_by_role('heading', name='Pentesting labs.', exact=True)).to_be_visible()
            check_layout('home')
            expect(page.locator('.landing-signal-field')).to_be_visible()
            expect(page.get_by_role('button', name='Animation disabled by reduced motion preference')).to_be_disabled()
            expect(page.locator('.lab-preview, .landing-field-notes, .landing-method')).to_have_count(0)

            page.goto(BASE + '/_preview/as/preview-player', wait_until='domcontentloaded')
            page.wait_for_url('**/guide')
            expect(page.get_by_role('heading', name='VIT Chennai pentesting guide')).to_be_visible()
            check_layout('guide')
            page.get_by_role('navigation', name='On this page').get_by_role('link', name='Rules of engagement').click()
            expect(page.locator('.guide-toc a[aria-current]')).to_have_attribute('href', '/guide#rules')

            catalog = {'challenges': labs, 'status': 'running'}
            page.route('**/challenges/api/catalog', lambda route: route.fulfill(json=catalog))
            page.goto(BASE + '/challenges/', wait_until='domcontentloaded')
            expect(page.get_by_role('heading', name='Header hunt', exact=True)).to_have_count(2)
            check_layout('challenges')
            page.get_by_label('Sort by', exact=True).select_option('points')
            expect(page.locator('.ca-challenge-card').first).to_contain_text('Access log')
            page.get_by_label('Sort by', exact=True).select_option('popular')
            expect(page.locator('.ca-challenge-card').first).to_contain_text('Packet notes')
            page.get_by_role('searchbox', name='Search challenges').fill('no-such-lab')
            expect(page.get_by_text('No challenges match your filters.')).to_be_visible()
            page.get_by_role('button', name='Clear filters', exact=True).first.click()
            expect(page.locator('.ca-challenge-card')).to_have_count(3)
            catalog['status'] = 'paused'
            page.reload(wait_until='domcontentloaded')
            expect(page.get_by_text('The event is paused.', exact=True)).to_be_visible()
            expect(page.locator('.challenges-next')).to_have_count(0)
            catalog.update(status='running', challenges=[dict(lab, solved=True) for lab in labs])
            page.reload(wait_until='domcontentloaded')
            expect(page.locator('.ca-challenge-card')).to_have_count(3)
            expect(page.locator('.challenges-next')).to_have_count(0)

            score = {'visible': True, 'started': True, 'rows': rows, 'nearby': [rows[1]], 'me': rows[1]}
            page.route('**/scoreboard/api/view', lambda route: route.fulfill(json=score))
            page.goto(BASE + '/scoreboard/', wait_until='domcontentloaded')
            expect(page.locator('.leaderboard-leaders article')).to_have_count(3)
            check_layout('leaderboard')
            page.get_by_label('Show', exact=True).select_option('nearby')
            expect(page.locator('.leaderboard-table tbody tr')).to_have_count(1)
            score['visible'] = False
            page.get_by_role('button', name='Refresh', exact=True).click()
            expect(page.locator('.leaderboard-leaders')).to_have_count(0)
            expect(page.locator('.leaderboard-table')).to_have_count(0)

            page.goto(BASE + '/_preview/as/preview-admin', wait_until='domcontentloaded')
            expect(page.get_by_role('heading', name='Dashboard', exact=True)).to_be_visible()
            check_layout('admin')
            expect(page.get_by_role('navigation', name='Operations shortcuts').get_by_role('link')).to_have_count(3)
            page.get_by_role('link', name='Refresh dashboard').click()
            expect(page.get_by_role('heading', name='Dashboard', exact=True)).to_be_visible()
            context.close()
    assert not errors, errors
    browser.close()
print('PASS: eight viewport/theme combinations across home, guide, challenges, leaderboard and admin; reduced motion, login destination, sorting/search, hidden standings and admin shortcuts.')
