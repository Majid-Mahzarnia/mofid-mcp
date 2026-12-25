# Sanitized for publication: the original matches private account records.
# The deployment-specific values are kept outside Git. Unconfigured means NOT_APPLICABLE.
INCIDENT_DATE = None

EXPECTED = {}

KEEP = set()

BUY_TITLE = None
SELL_TITLE = None

def resolve_known_incident(rows, normalize, number, date_key):
    if INCIDENT_DATE is None:
        return rows, {
            "status": "NOT_APPLICABLE",
            "excluded": []
        }

    incident = [
        r for r in rows
        if date_key(r["transaction_date"]) == INCIDENT_DATE
    ]

    if not incident:
        return rows, {
            "status": "NOT_APPLICABLE",
            "excluded": []
        }

    keys = {r["transaction_key"] for r in incident}

    if keys != set(EXPECTED) or len(incident) != 6:
        return rows, {
            "status": "SOURCE_CHANGED_REVIEW_REQUIRED",
            "excluded": []
        }

    for row in incident:
        p = row["payload"]
        title = normalize(p["عنوان"])

        if title == BUY_TITLE:
            side = "BUY"
        elif title == SELL_TITLE:
            side = "SELL"
        else:
            return rows, {
                "status": "SOURCE_CHANGED_REVIEW_REQUIRED",
                "excluded": []
            }

        signature = (
            side,
            number(p["بدهکار"]),
            number(p["بستانکار"]),
            number(p["مانده"])
        )

        if signature != EXPECTED[row["transaction_key"]]:
            return rows, {
                "status": "SOURCE_CHANGED_REVIEW_REQUIRED",
                "excluded": []
            }

    excluded = set(EXPECTED) - KEEP

    result = [
        r for r in rows
        if r["transaction_key"] not in excluded
    ]

    return result, {
        "status": "KNOWN_INCIDENT_RESOLVED",
        "date": "/".join(f"{x:02d}" for x in INCIDENT_DATE),
        "source_records": 6,
        "retained_records": 2,
        "excluded": sorted(excluded),
        "retained": sorted(KEEP),
        "basis": "MATCHED_TRADE_AMOUNTS_AND_BALANCE_CHAIN",
        "raw_database_modified": False
    }
