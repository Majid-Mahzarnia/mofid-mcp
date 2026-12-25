import json
import os
import tempfile
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

from monthly_financial import (
    get_monthly_financial_report,
    gregorian_to_jalali,
    date_key,
)

ROOT = Path('/var/lib/atlas-monthly-reports')
SOURCE = Path('/var/lib/portfolio-monthly/snapshot.json')

def atomic_write(target, data):
    fd, tmp = tempfile.mkstemp(dir=ROOT)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(
                data, f,
                ensure_ascii=False,
                allow_nan=False
            )
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o640)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def valid_period(value):
    try:
        y, m, d = date_key(value)
        if 1300 <= y <= 1500 and 1 <= m <= 12:
            return y, m
    except (ValueError, TypeError, AttributeError):
        pass
    return None

def main():
    now = datetime.now(ZoneInfo('Asia/Tehran'))
    y, m, d = gregorian_to_jalali(
        now.year, now.month, now.day
    )

    current = (y, m)
    current_key = f'{y:04d}-{m:02d}'

    source = json.loads(SOURCE.read_text())

    periods = {current}

    for row in source.get('transactions', []):
        raw = row.get('transaction_date') or row.get('date')
        period = valid_period(raw)
        if period and (y-2, 1) <= period <= current:
            periods.add(period)

    for row in source.get('opening_balances', []):
        raw = row.get('balance_date') or row.get('date')
        period = valid_period(raw)
        if period and (y-2, 1) <= period <= current:
            periods.add(period)

    for p in ROOT.glob('????-??.json'):
        try:
            yy, mm = map(int, p.stem.split('-'))
            if 1 <= mm <= 12 and (yy, mm) <= current:
                periods.add((yy, mm))
        except ValueError:
            continue

    generated = 0

    for yy, mm in sorted(periods):
        key = f'{yy:04d}-{mm:02d}'
        target = ROOT / (key + '.json')

        old = None

        if target.exists():
            old = json.loads(target.read_text())
            if old.get('archive_stage') == 'FINAL':
                continue

        report = get_monthly_financial_report(yy, mm)

        if report.get('status') not in ('PASS', 'PARTIAL'):
            if key == current_key:
                raise RuntimeError('Current report unavailable')
            print('HISTORICAL_UNAVAILABLE', key)
            continue

        final = report.get('final_profit_summary') or {}
        validation = report.get('validation') or {}
        evidence = report.get('final_evidence') or {}
        hami = report.get('hami_final_analysis') or {}

        if key == current_key:
            stage = 'PREVIEW' if d < 29 else 'PRELIMINARY'
        else:
            stage = 'CLOSED_PENDING_VERIFICATION'

            if (
                final.get('confirmed_monthly_profit') is not None
                and validation.get('history_complete') is True
                and evidence.get('opening_portfolio_verified') is True
                and hami.get('observed_credit_for_month') is not None
            ):
                stage = 'FINAL'

        report['archive_stage'] = stage
        report['archive_updated_at'] = now.isoformat()

        report['archive_metadata'] = {
            'schema_version': '2.2',
            'historical_reconstruction': key != current_key,
            'source_only': True,
            'current_period': current_key,
            'timezone': 'Asia/Tehran',
            'finalization_requires_verified_evidence': True,
        }

        if old:
            comparable = dict(report)
            previous = dict(old)

            comparable.pop('archive_updated_at', None)
            previous.pop('archive_updated_at', None)

            if comparable == previous:
                continue

        atomic_write(target, report)
        generated += 1
        print('ARCHIVED', key, stage)

    print(
        'ARCHIVE_COMPLETE',
        'periods=', len(periods),
        'updated=', generated
    )

if __name__ == '__main__':
    main()
