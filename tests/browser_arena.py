"""Verify the built participant app and the admin console against the local fixture."""

import os
from io import BytesIO

from PIL import Image

from playwright.sync_api import expect, sync_playwright


BASE = os.environ.get('UI_BASE_URL', 'http://127.0.0.1:5050')


def run():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get('PLAYWRIGHT_CHANNEL', 'msedge'), headless=True)
        player = browser.new_page(viewport={'width': 390, 'height': 844})
        admin = browser.new_page(viewport={'width': 1280, 'height': 900})
        errors = []
        for page in (player, admin):
            page.on('pageerror', lambda error: errors.append(str(error)))

        player.emulate_media(color_scheme='dark')
        player.goto(BASE)
        expect(player.get_by_role('heading', name='Pentesting labs', exact=True)).to_be_visible()
        player.get_by_role('link', name='Enter the arena').click()
        expect(player.get_by_text('@vitstudent.ac.in', exact=True)).to_be_visible()
        player.goto(BASE + '/_preview/as/preview-player?next=/profile')
        profile = player.locator('.ca-card').filter(has=player.get_by_role('heading', name='Operator profile'))
        backgrounds = set()
        for mode in ('dark', 'light'):
            expect(player.locator('html')).to_have_attribute('data-mode', mode)
            backgrounds.add(player.locator('body').evaluate('(body) => getComputedStyle(body).backgroundColor'))
            expect(profile).to_have_css('border-radius', '0px')
            expect(player.get_by_role('heading', name='Preview Player', exact=True)).to_be_visible()
            assert player.evaluate('document.documentElement.scrollWidth <= innerWidth')
            next_mode = 'light' if mode == 'dark' else 'dark'
            player.get_by_role('button', name=f'Switch to {next_mode} mode').click()
        assert len(backgrounds) == 2, 'Theme switch must change the page background.'
        player.reload()
        expect(player.locator('html')).to_have_attribute('data-mode', 'dark')
        player.get_by_role('button', name='Main navigation').click()
        player.get_by_role('link', name='Labs', exact=True).click()
        expect(player.get_by_role('link', name='Admin')).to_have_count(0)
        player.get_by_role('button', name='Web labs', exact=True).click()
        player.get_by_role('button', name='Other Web labs', exact=True).click()
        player.get_by_role('link', name='Open lab').click()
        expect(player).to_have_url(BASE + '/labs/1')
        expect(player.get_by_role('heading', level=1, name='Inspect the request', exact=True)).to_be_visible()
        player.get_by_role('button', name='Unlock Hint', exact=False).click()
        player.get_by_role('dialog').get_by_role('button', name='Unlock', exact=True).click()
        expect(player.get_by_text('Inspect the response headers.')).to_be_visible()
        player.get_by_role('textbox', name='Flag').fill('VIT{local_preview}')
        player.get_by_role('button', name='Submit flag').click()
        expect(player.get_by_role('heading', name='Solved', exact=True)).to_be_visible()
        player.get_by_role('button', name='Main navigation').click()
        player.get_by_role('link', name='Leaderboard').click()
        expect(player.locator('.leaderboard-own-row')).to_contain_text('100')
        player.get_by_role('combobox').select_option('nearby')
        expect(player.locator('.leaderboard-own-row')).to_be_visible()

        admin.emulate_media(color_scheme='dark')
        admin.goto(BASE + '/_preview/as/preview-admin')
        expect(admin.get_by_role('heading', name='Dashboard', exact=True)).to_be_visible()
        expect(admin.locator('html')).to_have_attribute('data-mode', 'dark')
        dark_background = admin.locator('body').evaluate('(body) => getComputedStyle(body).backgroundColor')
        admin.get_by_role('button', name='Switch to light mode').click()
        expect(admin.locator('html')).to_have_attribute('data-mode', 'light')
        assert admin.locator('body').evaluate('(body) => getComputedStyle(body).backgroundColor') != dark_background
        admin.goto(BASE + '/profile')
        expect(admin.get_by_role('heading', name='Operator profile')).to_be_visible()
        expect(admin.locator('html')).to_have_attribute('data-mode', 'light')
        admin.goto(BASE + '/admin/ctf-control')
        admin.get_by_label('Freeze public scoreboard').check()
        admin.get_by_role('button', name='Save scoreboard settings').click()
        expect(player.get_by_text('Standings frozen since', exact=False)).to_be_visible(timeout=35000)

        for path in ('labs', 'labs/create', 'labs/1/edit', 'users', 'users/2/activity',
                     'notifications', 'hint-logs', 'backups', 'submissions',
                     'ctf-control', 'docker/status', 'docker/settings', 'dynamic-flags'):
            response = admin.goto(BASE + '/admin/' + path)
            assert response.status == 200, path

        player.goto(BASE + '/profile/settings')
        picture = BytesIO()
        Image.new('RGB', (8, 8), (18, 58, 115)).save(picture, format='PNG')
        player.get_by_label('Profile picture', exact=True).set_input_files({
            'name': 'smoke-avatar.png', 'mimeType': 'image/png', 'buffer': picture.getvalue(),
        })
        player.get_by_role('button', name='Save', exact=True).click()
        expect(player.get_by_text('Profile settings saved.')).to_be_visible()
        player.goto(BASE + '/profile')
        expect(player.get_by_role('heading', name='Preview Player', exact=True)).to_be_visible()
        expect(player.get_by_role('link', name='Inspect the request')).to_be_visible()
        player.get_by_role('button', name='Preview Player account menu').click()
        player.get_by_role('button', name='Sign out').click()
        expect(player.get_by_role('link', name='Enter the arena')).to_be_visible()
        assert not errors, errors
        browser.close()
        print('PASS: mobile participant interface, hint and flag submission, live standings, admin theme and pages.')


if __name__ == '__main__':
    run()
