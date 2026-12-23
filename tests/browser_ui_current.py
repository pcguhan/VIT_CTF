"""Current UI smoke checks against scripts/preview_ui.py --arena (disposable data)."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = os.environ.get('UI_BASE_URL', 'http://127.0.0.1:5057')
OUT = Path(__file__).resolve().parents[1] / 'artifacts/ui'


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get('PLAYWRIGHT_CHANNEL', 'msedge'), headless=True)
        for width in (1440, 768, 390, 320):
            for mode in ('dark', 'light'):
                context = browser.new_context(viewport={'width': width, 'height': 960},
                                              is_mobile=width < 768, has_touch=width < 768)
                context.add_init_script(f"localStorage.setItem('ca-mode', '{mode}')")
                page = context.new_page()
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))

                def visit(path):
                    response = page.goto(BASE + path, wait_until='domcontentloaded')
                    assert response.status == 200, (path, response.status)
                    expect(page.locator('main')).to_be_visible()
                    page.wait_for_timeout(100)
                    assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth'), (path, width, mode, 'overflow')
                    expect(page.locator('html')).to_have_attribute('data-mode', mode)

                visit('/')
                expect(page.locator('#landing-title')).to_have_text('Pentestinglabs')
                expect(page.locator('.landing-masthead').get_by_role('link', name='Guide', exact=True)).to_have_count(0)
                expect(page.locator('.landing-masthead').get_by_role('link', name='Rules', exact=True)).to_have_count(0)
                expect(page.get_by_role('button', name=f'Switch to {"light" if mode == "dark" else "dark"} mode')).to_have_css('border-top-width', '0px')
                assert page.locator('canvas').evaluate('c => Math.abs(c.getBoundingClientRect().height - c.parentElement.getBoundingClientRect().height) < 1')
                heading = page.locator('#landing-title em')
                assert heading.evaluate('e => parseFloat(getComputedStyle(e).paddingInlineEnd) > 0')
                if width == 1440:
                    field = page.locator('.ca-magnetic-field')
                    box = field.bounding_box()
                    page.mouse.move(box['x'] + box['width'] - 5, box['y'] + box['height'] / 2)
                    page.wait_for_timeout(100)
                    assert field.locator('a').evaluate("e => parseFloat(e.style.getPropertyValue('--ca-magnet-x')) > 0")
                    page.mouse.move(0, 0)
                    page.emulate_media(reduced_motion='reduce')
                    expect(field.locator('a')).to_have_css('translate', 'none')
                    page.emulate_media(reduced_motion='no-preference')
                    page.wait_for_timeout(220)
                page.screenshot(path=str(OUT / f'current-home-{width}-{mode}.png'), full_page=True)

                visit('/_preview/as/preview-player')
                if width < 768:
                    page.get_by_role('button', name='Main navigation').click()
                navigation = page.locator('.ca-header-links')
                expect(navigation).to_have_attribute('data-glide-ready', 'true')
                navigation.get_by_role('link', name='Labs', exact=True).click()
                expect(page).to_have_url(BASE + '/labs/')
                page.get_by_role('button', name='Web labs', exact=True).click()
                page.get_by_role('button', name='Other Web labs', exact=True).click()
                expect(page.locator('.ca-challenge-card-meta')).to_be_visible()
                expect(page.locator('.ca-challenge-card-status')).to_be_empty()
                page.screenshot(path=str(OUT / f'current-labs-{width}-{mode}.png'), full_page=True)
                visit('/labs/1')
                expect(page.locator('.ca-breadcrumbs')).to_have_count(0)
                back = page.get_by_role('link', name='Back', exact=True)
                expect(back).to_have_attribute('href', '/labs/')
                expect(back).to_have_css('border-top-width', '0px')
                if width >= 768:
                    back.hover()
                    expect(back).not_to_have_css('background-color', 'rgba(0, 0, 0, 0)')
                for path in ('/guide', '/scoreboard/', '/profile'):
                    visit(path)
                    if path == '/guide' and width < 768:
                        page.set_viewport_size({'width': width, 'height': 1})
                        page.wait_for_timeout(100)
                        page.set_viewport_size({'width': width, 'height': 960})
                        page.wait_for_timeout(100)

                visit('/_preview/as/preview-admin')
                visit('/admin/labs')
                table = page.locator('.ca-admin-labs-table')
                expect(table.get_by_role('columnheader', name='Points', exact=True)).to_be_visible()
                expect(table.get_by_text('current / initial', exact=False)).to_have_count(0)
                name_width = table.get_by_role('columnheader', name='Name', exact=True).bounding_box()['width']
                category_width = table.get_by_role('columnheader', name='Category', exact=True).bounding_box()['width']
                assert name_width > category_width, (width, mode, name_width, category_width)
                page.screenshot(path=str(OUT / f'current-admin-labs-{width}-{mode}.png'), full_page=True)
                assert not errors, errors
                print(f'PASS {width}px {mode}: homepage/heading, themes, navigation, labs/details, guide, standings, profile and admin table; no page overflow/errors', flush=True)
                context.close()
        browser.close()


if __name__ == '__main__':
    run()
