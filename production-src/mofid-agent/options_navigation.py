"""Read-only navigation on the existing authenticated page; no login or order actions."""
from urllib.parse import urlsplit, parse_qs
import re
from options_ui_collector import GRIDS, norm
URL = 'https://tg.mofidonline.com/?activeTab=optionMainPortfolio'
TABS = {'trades':'معاملات امروز', 'positions':'موقعیت‌های من'}

def trusted(page, target=False):
    u = urlsplit(page.url)
    return (u.scheme == 'https' and u.hostname == 'tg.mofidonline.com'
            and u.port in (None,443) and u.username is None and u.password is None
            and (not target or (u.path == '/' and parse_qs(u.query).get('activeTab') == ['optionMainPortfolio'])))

def navigate_tabs(page):
    if not trusted(page):
        return
    response = page.goto(URL, wait_until='domcontentloaded', timeout=15000)
    if not trusted(page, True) or (response is not None and not response.ok):
        return
    for kind, title in TABS.items():
        if not trusted(page, True):
            return
        try:
            # Observed DIV controls only; ignore duplicate child text.
            pattern = re.compile(r'^[\s\u200c]*' + r'[\s\u200c]+'.join(map(re.escape, norm(title).split())) + r'[\s\u200c]*$')
            tab = page.locator('div[aria-selected]').filter(has_text=pattern)
            if tab.count() > 1:
                continue
            tab.wait_for(state='visible', timeout=5000)
            if tab.count() != 1 or not trusted(page, True):
                continue
            if tab.get_attribute('aria-selected') not in ('true', 'false'):
                continue
            tab.click(timeout=5000)
            if not trusted(page, True):
                return
            grid = page.locator('#' + GRIDS[kind][0])
            grid.wait_for(state='visible', timeout=5000)
            if grid.count() == 1 and tab.count() == 1 and tab.get_attribute('aria-selected') == 'true' and trusted(page, True):
                yield kind, page
        except Exception:
            continue
