"""Pure collector-side validation of normalized rows, not a Mofid wire schema."""
from collections import defaultdict

def tab(rows, *, complete):
    if complete is not True or not isinstance(rows, list):
        return {'status': 'NOT_RECEIVED', 'rows': None}
    return {'status': 'OK' if rows else 'EMPTY', 'rows': rows}

def reconcile_today(trades, positions, orders):
    result = {'trades_status': trades['status'], 'positions': positions,
              'orders_status': orders['status'], 'status': 'UNKNOWN',
              'executed_by_order': None, 'executions': None}
    if trades['status'] not in ('OK', 'EMPTY'):
        return result
    unique = {}
    for row in trades['rows']:
        eid = row.get('execution_id')
        if not isinstance(eid, str) or not eid.strip() or eid == 'UNKNOWN':
            return result
        qty = row.get('quantity')
        if type(qty) is not int or qty <= 0:
            return result
        if eid in unique and unique[eid] != row:
            result['status'] = 'CONFLICT'
            return result
        unique[eid] = dict(row)
    totals = defaultdict(int)
    for row in unique.values():
        if row.get('order_id'):
            totals[row['order_id']] += row['quantity']
    result.update(executions=list(unique.values()), executed_by_order=dict(totals), status='OK')
    if orders['status'] in ('OK', 'EMPTY'):
        result['order_reconciliation'] = [dict(order_id=o['order_id'], actual_filled=totals.get(o['order_id'], 0), reported_filled=o.get('reported_filled'), status=o.get('status')) for o in orders['rows']]
    return result
