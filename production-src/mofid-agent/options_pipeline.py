"""Development integration: consume already-open tabs, never navigate or publish."""
from datetime import datetime, timezone
from options_ui_collector import collect_open_tab
from options_execution import reconcile_today, tab

class OptionsCapture:
    def __init__(self):
        self._tabs = {}

    def observe(self, page, kind):
        if kind not in ('trades', 'positions'):
            raise ValueError('unsupported tab')
        self._tabs[kind] = dict(collect_open_tab(page, kind),
                                observed_at=datetime.now(timezone.utc).isoformat())

    def result(self):
        missing = dict(status='NOT_RECEIVED', source_status='UNKNOWN',
                       rows=None, complete=False, observed_at=None)
        grids = {k:self._tabs.get(k, missing.copy()) for k in ('trades','positions')}
        # UI evidence is never a verified execution or position feed.
        unknown = tab(None, complete=False)
        execution = reconcile_today(unknown, unknown, unknown)
        return dict(schema='atlas.options-ui.1', verified=False, complete=False,
                    decision='NO_TRADE', grids=grids, execution=execution,
                    source_confirmed_empty=None, execution_identity='UNKNOWN')
