"""Status-only bridge. Never supply financial rows or verified evidence."""
from datetime import datetime, timezone

STATES = {'UI_EMPTY','NOT_RECEIVED','UI_ROWS_UNVERIFIED','SCHEMA_UNKNOWN','UI_CONFLICT','STALE'}

def status_rows(payload, now):
    valid = isinstance(payload, dict) and payload.get('schema') == 'atlas.options-ui.1' and payload.get('verified') is False and payload.get('complete') is False
    grids = payload.get('grids') if valid else None
    result = []
    for kind in ('trades','positions'):
        item = grids.get(kind) if isinstance(grids,dict) else None
        state, stamp = 'NOT_RECEIVED', None
        if isinstance(item,dict) and item.get('status') in STATES and item.get('source_status') == 'UNKNOWN' and item.get('complete') is False:
            try:
                at = datetime.fromisoformat(item['observed_at'])
                age = (now-at).total_seconds()
                if 0 <= age <= 180:
                    state = item['status']
                    stamp = at.isoformat() if state != 'NOT_RECEIVED' else None
                elif age > 180:
                    state = 'STALE' if item['status'] != 'NOT_RECEIVED' else 'NOT_RECEIVED'
                    stamp = at.isoformat() if state == 'STALE' else None
            except (ValueError,TypeError,KeyError):
                pass
        result.append(dict(kind=kind,status=state,asof=stamp,source='MOFID_OPTIONS_UI',source_status='UNKNOWN',execution_identity='UNKNOWN',verified=False,decision='NO_TRADE'))
    return result
