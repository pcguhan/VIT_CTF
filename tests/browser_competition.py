"""Verify lab filtering and standings without modifying event state."""
import os
from playwright.sync_api import sync_playwright, expect
from browser_ui import BASE, login

with sync_playwright() as p:
    browser=p.chromium.launch(channel=os.environ.get('PLAYWRIGHT_CHANNEL', 'msedge'),headless=True)
    page=browser.new_page(viewport={'width':390,'height':844})
    errors=[]
    page.on('pageerror',lambda error:errors.append(str(error)))
    login(page,'preview-player')
    page.goto(BASE+'/labs/')
    page.get_by_role('button',name='Web labs',exact=True).click()
    page.get_by_role('button',name='Other Web labs',exact=True).click()
    expect(page.locator('.ca-challenge-card')).to_have_count(1)
    search=page.get_by_role('searchbox',name='Search labs')
    search.fill('no matching lab')
    expect(page.get_by_text('No labs match your filters.')).to_be_visible()
    page.get_by_role('button',name='Clear filters').first.click()
    expect(page.locator('.ca-challenge-card')).to_have_count(1)
    solved = page.locator('.ca-challenge-card-solve-state').inner_text().strip() == 'Solved'
    page.get_by_label('Unsolved only').check()
    expect(page.locator('.ca-challenge-card')).to_have_count(0 if solved else 1)
    page.goto(BASE+'/challenges/1')
    page.wait_for_url('**/labs/1')
    expect(page.get_by_role('heading',name='Inspect the request')).to_be_visible()
    page.goto(BASE+'/scoreboard/')
    page.get_by_label('Show',exact=True).select_option('nearby')
    page.get_by_role('button',name='Refresh',exact=True).click()
    expect(page.get_by_role('heading',name='Leaderboard',exact=True)).to_be_visible()
    assert not errors,errors
    browser.close()
print('PASS: lab search, reset, unsolved filtering, legacy redirect and standings refresh.')
