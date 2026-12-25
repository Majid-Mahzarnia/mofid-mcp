import json
import re
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = Path('/var/lib/atlas-monthly-reports')

def monthly_index():
    out = []

    for p in sorted(
        ROOT.glob('????-??.json'),
        reverse=True
    ):
        r = json.loads(p.read_text())

        f = r.get('final_profit_summary') or {}
        h = r.get('hami_final_analysis') or {}
        v = r.get('validation') or {}

        out.append({
            'period': p.stem,
            'stage': r.get('archive_stage'),
            'status': r.get('status'),
            'profit': f.get('confirmed_monthly_profit'),
            'scenario': f.get('combined_profit_scenario'),
            'return_percent':
                f.get('combined_return_scenario_percent'),
            'hami_posted': h.get('observed_credit_for_month'),
            'hami_estimate':
                h.get('calibrated_full_month_estimate'),
            'archive_updated_at': r.get('archive_updated_at'),
            'history_complete': v.get('history_complete'),
        })

    return out

def monthly_read(period):
    if not re.fullmatch(
        r'[0-9]{4}-(0[1-9]|1[0-2])', period
    ):
        raise ValueError('Invalid period')

    report = json.loads(
        (ROOT / (period + '.json')).read_text()
    )

    now = datetime.now(ZoneInfo('Asia/Tehran'))
    next_hour = now.replace(
        minute=0, second=0, microsecond=0
    ) + timedelta(hours=1)

    report['schedule'] = {
        'timezone': 'Asia/Tehran',
        'interval': 'hourly',
        'preliminary_day': 29,
        'next_expected_run': next_hour.isoformat(),
        'last_archive_update':
            report.get('archive_updated_at'),
    }

    return report
