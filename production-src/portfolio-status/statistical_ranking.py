import math
import sqlite3

from collections import Counter
from contextlib import closing
from datetime import datetime, timezone

VERSION = "1.1.0"

DATABASE = (
    "file:/home/mofid-agent/database/market.db?mode=ro"
)

WEIGHTS = {
    "all": 0.30,
    "90": 0.25,
    "30": 0.25,
    "10": 0.20
}

MIN_CANDLES = 121
MIN_TRADE_VALUE_IRR = 50_000_000_000
MAX_RESULTS = 50


def numeric(value):

    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def greater(value, limit):

    return numeric(value) and value > limit


def score(windows):

    return round(
        sum(
            windows[key]["positive_percent"] * weight
            for key, weight in WEIGHTS.items()
        ), 6
    )


def build_statistical_ranking(symbols):

    with closing(sqlite3.connect(
        DATABASE,
        uri=True,
        timeout=5
    )) as db:

        db.execute("PRAGMA query_only=ON")

        market = {
            isin: (price, trade_value)
            for isin, price, trade_value in db.execute("""
                SELECT
                    isin,
                    price_irr,
                    trade_value_irr
                FROM market_universe
            """)
        }

        classification = dict(db.execute("""
            SELECT
                u.isin,
                CASE
                    WHEN u.asset_group <> 'EQUITY'
                        THEN 'NON_EQUITY'

                    WHEN SUBSTR(u.isin,-1) = '1'
                        THEN 'PRIMARY_CANDIDATE'

                    WHEN SUBSTR(u.isin,-1) = '3'
                        AND p.isin IS NOT NULL
                        AND p.company IS NOT NULL
                        AND p.company <> ''
                        AND p.company = u.company
                        AND u.symbol = p.symbol || '3'
                        THEN 'SECONDARY_PAIRED'

                    ELSE 'REVIEW_REQUIRED'
                END
            FROM market_universe u
            LEFT JOIN market_universe p
                ON p.isin = SUBSTR(u.isin,1,11)||'1'
                AND SUBSTR(u.isin,-1) = '3'
                AND p.asset_group = 'EQUITY'
        """))

    raw_equity = [
        item for item in symbols.values()
        if item.get("asset_group") == "EQUITY"
    ]

    classification_counts = Counter(
        classification.get(
            item.get("isin"),
            "REVIEW_REQUIRED"
        )
        for item in raw_equity
    )

    equity = [
        item for item in raw_equity
        if classification.get(item.get("isin"))
            == "PRIMARY_CANDIDATE"
    ]

    dates = [
        item.get("research", {}).get("last_candle_date")
        for item in equity
        if item.get("research", {}).get("status") == "VALID"
    ]

    dates = [
        value for value in dates
        if isinstance(value, str)
    ]

    latest_date = max(dates, default=None)

    rejected = Counter()
    candidates = []
    historical_valid = 0
    positive_filter_passed = 0

    for item in equity:

        research = item.get("research", {})

        if research.get("status") != "VALID":

            rejected["HISTORY_UNAVAILABLE"] += 1
            continue

        historical_valid += 1

        stats = research.get("return_statistics") or {}
        windows = stats.get("windows") or {}

        fields = research.get("technical_fields") or {}

        def technical(key):

            return fields.get("indicators." + key)

        if not all(
            windows.get(key, {}).get("status") == "VALID"
            and greater(
                windows.get(key, {}).get("positive_percent"),
                50
            )
            for key in WEIGHTS
        ):

            rejected["POSITIVE_DAYS_FILTER"] += 1
            continue

        positive_filter_passed += 1

        if research.get("last_candle_date") != latest_date:

            rejected["STALE_HISTORY"] += 1
            continue

        candles = stats.get("available_candles", 0)

        if not numeric(candles) or candles < MIN_CANDLES:

            rejected["INSUFFICIENT_HISTORY"] += 1
            continue

        if not all(
            windows.get(key, {}).get("status") == "VALID"
            and greater(
                windows.get(key, {}).get(
                    "cumulative_return_percent"
                ), 0
            )
            for key in ("1", "3", "30", "90")
        ):

            rejected["RETURN_FILTER"] += 1
            continue

        pf = windows["all"].get("daily_profit_factor")

        if not greater(pf, 1):

            rejected["PROFIT_FACTOR"] += 1
            continue

        rsi = technical("rsi14")

        if not numeric(rsi) or not 50 <= rsi <= 70:

            rejected["RSI_FILTER"] += 1
            continue

        if technical("trend") != "UPTREND":

            rejected["TREND_FILTER"] += 1
            continue

        volume = technical("volume_ratio")

        if not numeric(volume) or volume < 1:

            rejected["VOLUME_FILTER"] += 1
            continue

        financial = item.get("financial_fields") or {}

        eps = financial.get("eps")

        if item.get("financial_cache_fresh") is not True:

            rejected["FINANCIAL_STALE"] += 1
            continue

        if not greater(eps, 0):

            rejected["EPS_FILTER"] += 1
            continue

        price, trade_value = market.get(
            item["isin"], (None, None)
        )

        if (
            not greater(price, 0)
            or not numeric(trade_value)
            or trade_value < MIN_TRADE_VALUE_IRR
        ):

            rejected["LIQUIDITY_FILTER"] += 1
            continue

        candidates.append({

            "isin": item["isin"],
            "symbol": item["symbol"],
            "score": score(windows),

            "price_irr": price,
            "trade_value_irr": trade_value,
            "last_candle_date": latest_date,
            "candles": candles,

            "positive_percent": {
                key: windows[key]["positive_percent"]
                for key in WEIGHTS
            },

            "returns_percent": {
                key: windows[key]["cumulative_return_percent"]
                for key in ("1", "3", "30", "90")
            },

            "daily_profit_factor": pf,
            "rsi14": rsi,
            "volume_ratio": volume,
            "eps": eps,
            "pe": financial.get("pe"),
            "group_pe": financial.get("gpe"),

            "maximum_drawdown90_percent": (
                windows["90"]["maximum_drawdown_percent"]
            ),

            "live_quote_verified": False,
            "trade_signal": False
        })

    candidates.sort(
        key=lambda item: (
            -item["score"],
            -item["daily_profit_factor"],
            item["isin"]
        )
    )

    for rank, item in enumerate(candidates, 1):

        item["rank"] = rank

    return {

        "status": "OK" if latest_date else "UNAVAILABLE",
        "version": VERSION,

        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),

        "mode": "INDEPENDENT_STATISTICAL_RESEARCH",

        "latest_candle_date": latest_date,

        "equity_universe": len(equity),
        "raw_equity_universe": len(raw_equity),
        "classification_counts": dict(classification_counts),
        "secondary_equities_excluded": (
            classification_counts["SECONDARY_PAIRED"]
        ),
        "classification_review_required": (
            classification_counts["REVIEW_REQUIRED"]
        ),
        "classification_method": (
            "INFERRED_ISIN_SYMBOL_COMPANY_MATCH"
        ),
        "official_classification_verified": False,
        "ranking_scope": "PRIMARY_EQUITY_CANDIDATES",
        "historical_valid": historical_valid,
        "positive_filter_passed": positive_filter_passed,

        "eligible_candidates": len(candidates),
        "published_candidates": min(
            len(candidates), MAX_RESULTS
        ),

        "rejected_by_first_reason": dict(rejected),

        "score_weights": WEIGHTS,

        "minimum_candles": MIN_CANDLES,
        "minimum_trade_value_irr": MIN_TRADE_VALUE_IRR,

        "production_strategy_approved": False,
        "live_quote_verified": False,
        "trading_rankings_modified": False,
        "trading_actions": False,

        "limitations": [
            "Exploratory statistical ranking",
            "Historical positive days are not profit probability",
            "Latest available candle may differ from live market",
            "Liquidity values are cached",
            "Financial ratios are not full fundamental analysis",
            "Primary equity classification is inferred, not official",
            "Paired secondary equity instruments are excluded",
            "Unresolved classifications are excluded from this ranking",
            "Ranking weights are not independently validated",
            "No portfolio holdings exclusions"
        ],

        "top50": candidates[:MAX_RESULTS]
    }


def self_test():

    windows = {
        "all": {"positive_percent": 60},
        "90": {"positive_percent": 60},
        "30": {"positive_percent": 60},
        "10": {"positive_percent": 60}
    }

    assert score(windows) == 60

    assert not numeric(float("nan"))
    assert not numeric(float("inf"))
    assert not numeric(True)

    assert not greater(None, 0)
    assert not greater(50, 50)
    assert greater(51, 50)

    print("RANKING_SELF_TEST: PASS")


if __name__ == "__main__":

    self_test()
