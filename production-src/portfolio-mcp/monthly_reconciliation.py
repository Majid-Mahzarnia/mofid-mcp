import re
from collections import defaultdict

def reconcile_transactions(rows, normalize, number, date_key):
    buckets = defaultdict(list)
    unidentified = []
    conflicts = []
    duplicates = []
    accepted = []

    for row in rows:
        p = row["payload"]
        title = normalize(p.get("عنوان"))
        desc = normalize(p.get("شرح"))

        if not title.startswith(("خرید ", "فروش ")):
            accepted.append(row)
            continue

        match = re.search(
            r"شماره\s+اعلامیه\s+([A-Za-z0-9_-]+)",
            desc
        )

        if not match:
            unidentified.append(row["transaction_key"])
            accepted.append(row)
            continue

        notice = match.group(1).upper()
        buckets[notice].append(row)

    for notice, items in buckets.items():
        signatures = defaultdict(list)

        for row in items:
            p = row["payload"]

            signature = (
                date_key(row["transaction_date"]),
                normalize(p.get("عنوان")),
                normalize(p.get("شرح")),
                number(p["بدهکار"]),
                number(p["بستانکار"]),
                number(p["مانده"])
            )

            signatures[signature].append(row)

        if len(signatures) > 1:
            conflicts.append({
                "notice": notice,
                "transaction_keys": [
                    r["transaction_key"] for r in items
                ]
            })
            accepted.extend(items)
            continue

        group = next(iter(signatures.values()))
        group = sorted(
            group,
            key=lambda r: r["transaction_key"]
        )

        accepted.append(group[0])

        for duplicate in group[1:]:
            duplicates.append({
                "notice": notice,
                "retained": group[0]["transaction_key"],
                "excluded": duplicate["transaction_key"]
            })

    return accepted, {
        "input_count": len(rows),
        "accepted_count": len(accepted),
        "duplicate_count": len(duplicates),
        "duplicates": duplicates,
        "conflicts": conflicts,
        "unidentified_trades": unidentified,
        "identity_verified": False
    }


def order_balance_day(rows, previous=None):
    if not rows:
        return [], True

    def before(row):
        return (
            row["balance"]
            + row["debit"]
            - row["credit"]
        )

    starts = defaultdict(list)
    degree = defaultdict(int)

    for i, row in enumerate(rows):
        a = before(row)
        b = row["balance"]

        starts[a].append(i)
        degree[a] += 1
        degree[b] -= 1

    positive = [
        k for k, v in degree.items() if v == 1
    ]

    negative = [
        k for k, v in degree.items() if v == -1
    ]

    if any(abs(v) > 1 for v in degree.values()):
        return rows, False

    if len(positive) == 1 and len(negative) == 1:
        start = positive[0]

        if previous is not None and previous != start:
            return rows, False

    elif not positive and not negative:
        if previous is None or previous not in starts:
            return rows, False

        start = previous

    else:
        return rows, False

    used = set()
    solutions = []
    path = []
    budget = 100000

    def search(balance):
        nonlocal budget

        budget -= 1

        if budget < 0 or len(solutions) > 1:
            return

        if len(path) == len(rows):
            solutions.append(list(path))
            return

        for idx in starts.get(balance, []):
            if idx in used:
                continue

            used.add(idx)
            path.append(idx)

            search(rows[idx]["balance"])

            path.pop()
            used.remove(idx)

            if budget < 0 or len(solutions) > 1:
                return

    if len(rows) > 500:
        return rows, False

    search(start)

    if budget < 0 or len(solutions) != 1:
        return rows, False

    return [rows[i] for i in solutions[0]], True
