"""Read only grids already visible in the existing authenticated context."""
from urllib.parse import urlsplit
from options_ui_collector import GRIDS
from options_browser_bridge import capture_authorized_tabs

def open_tabs(context):
    for kind, (grid, _) in GRIDS.items():
        matches = []
        for page in context.pages:
            try:
                u = urlsplit(page.url)
                if u.scheme != 'https' or u.hostname != 'tg.mofidonline.com' or u.port not in (None,443):
                    continue
                loc = page.locator('#' + grid)
                if loc.count() == 1 and loc.is_visible():
                    matches.append(page)
            except Exception:
                continue
        if len(matches) == 1:
            yield kind, matches[0]

def capture_context(context, spool, *, owner, page=None):
    from options_navigation import navigate_tabs
    provider = (lambda: navigate_tabs(page)) if page is not None and any(p is page for p in context.pages) else (lambda: open_tabs(context)) if page is None else None
    capture_authorized_tabs(provider, spool, owner=owner)
