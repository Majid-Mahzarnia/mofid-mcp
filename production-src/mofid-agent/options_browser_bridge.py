"""Capture already-open tabs sequentially; no navigation or authentication."""
from options_pipeline import OptionsCapture
from options_handoff import refresh_status

def capture_authorized_tabs(open_tabs, spool, *, owner):
    def capture():
        c = OptionsCapture()
        if open_tabs is not None:
            seen = set()
            for kind, page in open_tabs():
                if kind not in ('trades', 'positions') or kind in seen:
                    raise ValueError('INVALID_TAB_SEQUENCE')
                seen.add(kind)
                c.observe(page, kind)
        return c.result()
    refresh_status(capture, spool, owner=owner)
