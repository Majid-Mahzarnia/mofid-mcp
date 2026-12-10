import json
import math

from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

TEHRAN = ZoneInfo("Asia/Tehran")

def positive(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )

def timestamp(value):

    if not isinstance(value, str):
        raise ValueError("INVALID_TIMESTAMP")

    if ":" not in value:
        raise ValueError("TIMESTAMP_WITHOUT_TIME")

    dt = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    return dt if dt.tzinfo else dt.replace(
        tzinfo=TEHRAN
    )


def historical_nav(db, now):

    results = {}

    rows = db.execute("""
        SELECT isin, observed_at, payload_json
        FROM fund_nav_observations
        WHERE status = 'VALID'
        ORDER BY observed_at DESC, run_id DESC
    """)

    for isin, observed_at, raw in rows:

        if isin in results:
            continue

        try:

            data = json.loads(raw)

            if data.get("validated") is not True:
                continue

            if data.get("identity_validation") != "RESPONSE_ISIN":
                continue

            nav = data.get("nav_cancel_irr")
            price = data.get("market_price_irr")

            if not positive(nav) or not positive(price):
                continue

            observed = timestamp(observed_at)
            nt = timestamp(data.get("nav_date"))
            qt = timestamp(data.get("quote_date"))

            if observed > now:
                continue

            ages = (
                (observed - nt).total_seconds(),
                (observed - qt).total_seconds()
            )

            if min(ages) < -300 or max(ages) > 86400:
                continue

            if nt.astimezone(TEHRAN).date() != \
               qt.astimezone(TEHRAN).date():
                continue

            if abs((nt - qt).total_seconds()) > 7200:
                continue

            premium = (price / nav - 1) * 100

            stored = data.get("premium_percent")

            if (
                not isinstance(stored, (int, float))
                or isinstance(stored, bool)
                or not math.isfinite(stored)
                or not math.isfinite(premium)
                or abs(stored - premium) > 0.001
            ):
                continue

            results[isin] = {
                "status": "HISTORICALLY_VALID",
                "observed_at": observed.isoformat(),
                "nav_date": nt.isoformat(),
                "quote_date": qt.isoformat(),
                "nav_irr": nav,
                "market_price_irr": price,
                "premium_percent": round(premium, 4),
                "nav_age_hours": round(
                    (now - nt).total_seconds() / 3600, 3
                ),
                "quote_age_hours": round(
                    (now - qt).total_seconds() / 3600, 3
                ),
                "valid_at_observation": True,
                "current_quote_verified": False,
                "ranking_eligible": False,
                "trade_signal": False
            }

        except (
            ValueError,
            TypeError,
            AttributeError,
            OverflowError
        ):
            continue

    return results


def research(db):

    now = datetime.now(timezone.utc)

    historical = historical_nav(db, now)

    counts = Counter()
    groups = Counter()
    group_valid = Counter()
    results = {}

    rows = db.execute("""
        SELECT u.isin, u.symbol, u.asset_group,
               n.status, n.payload_json
        FROM market_universe u

        LEFT JOIN fund_nav_observations n
          ON n.isin = u.isin
         AND NOT EXISTS (
            SELECT 1
            FROM fund_nav_observations x
            WHERE x.isin = n.isin
              AND (
                   x.observed_at > n.observed_at
                   OR (
                       x.observed_at = n.observed_at
                       AND x.run_id > n.run_id
                   )
              )
         )

        WHERE u.asset_group LIKE '%FUND%'
    """)

    for isin, symbol, group, status, raw in rows:

        groups[group] += 1

        item = {
            "symbol": symbol,
            "asset_group": group,
            "ranking_eligible": False,
            "trade_signal": False
        }

        try:

            if raw is None:
                raise ValueError("NO_NAV_OBSERVATION")

            data = json.loads(raw)

            if (
                status != "VALID"
                or data.get("validated") is not True
            ):
                raise ValueError(
                    "SOURCE_NAV_UNVALIDATED"
                )

            if data.get("identity_validation") != "RESPONSE_ISIN":
                raise ValueError("IDENTITY_UNVERIFIED")

            nav = data.get("nav_cancel_irr")
            price = data.get("market_price_irr")

            if not positive(nav) or not positive(price):
                raise ValueError("INVALID_NAV_OR_PRICE")

            nt = timestamp(data.get("nav_date"))
            qt = timestamp(data.get("quote_date"))

            nav_age = (now - nt).total_seconds()
            quote_age = (now - qt).total_seconds()

            if min(nav_age, quote_age) < -300:
                raise ValueError("FUTURE_TIMESTAMP")

            if max(nav_age, quote_age) > 86400:
                raise ValueError("STALE_DATA")

            if nt.astimezone(TEHRAN).date() != \
               qt.astimezone(TEHRAN).date():
                raise ValueError("DATE_MISMATCH")

            if abs((nt - qt).total_seconds()) > 7200:
                raise ValueError("TIME_GAP_EXCEEDED")

            premium = (price / nav - 1) * 100

            if not math.isfinite(premium):
                raise ValueError("INVALID_PREMIUM")

            stored = data.get("premium_percent")

            if not isinstance(stored, (int, float)) \
               or not math.isfinite(stored) \
               or abs(stored - premium) > 0.001:
                raise ValueError("PREMIUM_MISMATCH")

            item.update({
                "status": "VALID_NAV_RESEARCH",
                "nav_irr": nav,
                "stored_market_price_irr": price,
                "premium_percent": round(premium, 4),
                "nav_date": nt.isoformat(),
                "quote_date": qt.isoformat(),
                "nav_age_hours": round(nav_age / 3600, 3),
                "quote_age_hours": round(quote_age / 3600, 3),
                "live_quote_verified": False
            })

            group_valid[group] += 1

        except (ValueError, TypeError, AttributeError) as exc:

            allowed = {
                "NO_NAV_OBSERVATION",
                "SOURCE_NAV_UNVALIDATED",
                "IDENTITY_UNVERIFIED",
                "INVALID_NAV_OR_PRICE",
                "INVALID_TIMESTAMP",
                "TIMESTAMP_WITHOUT_TIME",
                "FUTURE_TIMESTAMP",
                "STALE_DATA",
                "DATE_MISMATCH",
                "TIME_GAP_EXCEEDED",
                "INVALID_PREMIUM",
                "PREMIUM_MISMATCH"
            }

            item["status"] = (
                str(exc) if str(exc) in allowed
                else "INVALID_SOURCE"
            )

        item["last_valid_historical_nav"] = historical.get(isin)

        counts[item["status"]] += 1
        results[isin] = item

    return {
        "status": "OK",
        "model": "NAV_RESEARCH_V2",
        "historically_valid_nav": sum(
            isin in historical for isin in results
        ),
        "historical_nav_included_in_scoring": False,
        "fund_count": len(results),
        "status_counts": dict(counts),
        "fund_groups": dict(groups),
        "validated_by_group": dict(group_valid),
        "validated_nav": counts["VALID_NAV_RESEARCH"],
        "nav_records": db.execute(
            "SELECT COUNT(*) FROM fund_nav"
        ).fetchone()[0],
        "nav_observations": db.execute(
            "SELECT COUNT(*) FROM fund_nav_observations"
        ).fetchone()[0],
        "full_fund_valuation": False,
        "included_in_scoring": False,
        "live_execution_verified": False,
        "symbols": results
    }
