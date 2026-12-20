"""Run against a fresh scripts/preview_ui.py instance using local Edge."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE = os.environ.get('UI_BASE_URL', 'http://127.0.0.1:5050')


def login(page, name):
    page.goto(BASE + '/_preview/as/' + name)
    page.wait_for_url(BASE + ('/admin/' if name == 'preview-admin' else '/guide'))


def run():
    from playwright.sync_api import expect
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get('PLAYWRIGHT_CHANNEL', 'msedge'), headless=True)
        context = browser.new_context(viewport={'width':1440,'height':1000})
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(BASE)
        expect(page.get_by_role('heading', name='Pentesting labs.', exact=True)).to_be_visible()
        expect(page.get_by_text('Individual capture the flag competition', exact=True)).to_have_count(0)
        page.get_by_role('link', name='Read the guide').click()
        expect(page.get_by_role('heading', name='VIT Chennai pentesting guide')).to_be_visible()
        login(page, 'preview-player')
        for mode in ('dark','light'):
            page.evaluate('(mode) => localStorage.setItem("ca-mode", mode)',mode)
            for width in (1440,768,390,320):
                page.set_viewport_size({'width':width,'height':1000})
                for path in ('/guide','/labs/','/labs/1','/profile'):
                    response=page.goto(BASE+path)
                    assert response.status==200,(path,response.status)
                    expect(page.locator('html')).to_have_attribute('data-mode',mode)
                    page.locator('main').wait_for()
                    page.wait_for_timeout(150)
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'),(path,mode,width)
        login(page,'preview-admin')
        for path in ('/admin/','/admin/labs','/admin/labs/create','/admin/labs/1/edit','/admin/users','/admin/settings','/admin/notifications','/admin/hint-logs','/admin/backups','/admin/docker/status','/admin/docker/settings','/admin/dynamic-flags'):
            response=page.goto(BASE+path)
            assert response.status==200,(path,response.status)
        assert not errors,errors
        browser.close()
    print('PASS: public guide, authenticated pages across four widths and both modes, admin routes, no browser errors.')


if __name__ == '__main__':
    run()
