#!/usr/bin/env python3
# PORTFOLIO_UNIVERSE_NORMALIZATION_V92

import ast
import collections
import datetime as dt
import hashlib
import json
import math
import os
import pathlib
import re
import sqlite3
import subprocess
import time

VERSION = "9.2.0"

MARKET = pathlib.Path(
    "/home/mofid-agent/database/market.db"
)

RESEARCH = pathlib.Path(
    "/var/lib/portfolio-research/research.db"
)

STATE = pathlib.Path(
    "/var/lib/portfolio-universe"
)

SELECTOR = pathlib.Path(
    "/opt/mofid-agent/market_batch_selector.py"
)

SCANNER = pathlib.Path(
    "/opt/mofid-agent/scan_market.py"
)

BASELINE_REPORT = pathlib.Path(
    "/root/market-gap-diagnostics-"
    "20261209-172341-045618.json"
)

MIN_HISTORY = 60
MAX_SCAN_RUNS = 150

KNOWN_GROUPS = {1, 3, 4, 5, 8, 31, 32, 43}

IRAN = dt.timezone(
    dt.timedelta(hours=3, minutes=30)
)

NOW = dt.datetime.now(dt.timezone.utc)
STARTED = time.monotonic()

ISIN_PATTERN = re.compile(
    r"^[A-Z]{2}[A-Z0-9]{10}$"
)

ISIN_IN_TEXT = re.compile(
    r"\bIR[A-Z0-9]{10}\b"
)

REASONS = (
    "NO_TWO_SIDED_QUOTE",
    "STATE_NOT_A",
    "SUMMARY_MISSING",
    "INSUFFICIENT_HISTORY",
    "INVALID_DAILY_HISTORY",
    "INVALID_OHLCV",
    "DUPLICATE_TRADING_DATE",
    "HISTORY_UNAVAILABLE",
    "AUTH_REQUIRED",
    "HTTP_401",
    "HTTP_403",
    "HTTP_429",
    "HTTP_500",
    "HTTP_502",
    "HTTP_503",
    "HTTP_504",
    "JSONDECODEERROR",
    "VALUEERROR",
    "KEYERROR",
    "TYPEERROR",
    "TIMEOUT"
)

REASON_RE = re.compile(
    r"\b(" + "|".join(REASONS) + r")\b",
    re.IGNORECASE
)

SKIP_KEYS = {
    "skipped",
    "skips",
    "skipped_symbols",
    "skipped_instruments",
    "skipped_items",
    "skip_details",
    "skip_reasons",
    "excluded",
    "rejected"
}


def section(title):

    print("\n" + "=" * 76)
    print(title)
    print("=" * 76, flush=True)


def connect(path):

    db = sqlite3.connect(
        path.as_uri() + "?mode=ro",
        uri=True,
        timeout=5
    )

    db.row_factory = sqlite3.Row

    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA busy_timeout=5000")

    return db


def columns(db, table):

    if not re.fullmatch(
        r"[a-zA-Z0-9_]+", table
    ):

        raise ValueError("INVALID_TABLE_NAME")

    return {
        r["name"]
        for r in db.execute(
            f"PRAGMA table_info({table})"
        )
    }


def require(db, table, needed):

    missing = needed - columns(db, table)

    if missing:

        raise RuntimeError(
            f"SCHEMA_MISMATCH: "
            f"{table}: {sorted(missing)}"
        )


def optional(db, table, needed, query):

    missing = needed - columns(db, table)

    if missing:

        print(
            "OPTIONAL_SOURCE_UNAVAILABLE:",
            table,
            sorted(missing)
        )

        return []

    return [
        dict(r)
        for r in db.execute(query)
    ]


def decode(value):

    if isinstance(value, (dict, list)):
        return value

    try:
        return json.loads(value)
    except Exception:
        return None


def number(value):

    try:

        n = float(value)

        if math.isfinite(n):
            return n

    except Exception:
        pass

    return None


def integer(value, default=0):

    try:
        return int(value)
    except Exception:
        return default


def normalize_text(value):

    text = str(value or "").translate(
        str.maketrans({
            "ي": "ی",
            "ك": "ک",
            "ة": "ه",
            "ۀ": "ه",
            "\u200c": "",
            "\u200f": "",
            "\u200e": "",
            "ـ": "",
            "۰": "0",
            "۱": "1",
            "۲": "2",
            "۳": "3",
            "۴": "4",
            "۵": "5",
            "۶": "6",
            "۷": "7",
            "۸": "8",
            "۹": "9",
            "٠": "0",
            "١": "1",
            "٢": "2",
            "٣": "3"
        })
    )

    return re.sub(
        r"\s+", "", text
    ).casefold()


def percent(n, d):

    if not d:
        return None

    return round(
        100 * n / d, 2
    )


def show_counts(counter, total=None):

    for key, count in counter.most_common():

        if total:

            print(
                f"{str(key):<46}"
                f"{count:>6,}"
                f"   {percent(count,total):6.2f}%"
            )

        else:

            print(
                f"{str(key):<46}"
                f"{count:>6,}"
            )


def safe_reason(value):

    if not isinstance(value, str):
        return None

    match = REASON_RE.search(value)

    return (
        match.group(1).upper()
        if match else None
    )


def direct_isin(item):

    for key in [
        "isin",
        "symbolIsin",
        "instrumentIsin",
        "symbol_isin",
        "instrument_id",
        "instrumentId",
        "InsCode"
    ]:

        value = item.get(key)

        if isinstance(value, str):

            value = value.upper()

            if ISIN_PATTERN.fullmatch(value):
                return value

    return None


def direct_reason(item):

    for key in [
        "reason",
        "skip_reason",
        "error",
        "reason_code",
        "skipReason",
        "error_code",
        "status",
        "message"
    ]:

        reason = safe_reason(
            item.get(key)
        )

        if reason:
            return reason

    return None


def find_evidence(
    value,
    inherited_isin=None,
    skip_context=False,
    depth=0
):

    if depth > 25:
        return

    if isinstance(value, dict):

        isin = (
            direct_isin(value)
            or inherited_isin
        )

        reason = direct_reason(value)

        if isin and reason:
            yield isin, reason

        for key, child in value.items():

            key = str(key)

            current_context = (
                skip_context
                or key.lower() in SKIP_KEYS
            )

            child_isin = isin

            if (
                current_context
                and ISIN_PATTERN.fullmatch(
                    key.upper()
                )
            ):

                child_isin = key.upper()

            if (
                current_context
                and child_isin
                and isinstance(child, str)
            ):

                found = safe_reason(child)

                if found:

                    yield child_isin, found

            elif isinstance(child, (dict, list)):

                yield from find_evidence(
                    child,
                    child_isin,
                    current_context,
                    depth + 1
                )

    elif isinstance(value, list):

        for child in value:

            yield from find_evidence(
                child,
                inherited_isin,
                skip_context,
                depth + 1
            )


def source_audit(path):

    result = {
        "path": str(path),
        "available": False,
        "markers": [],
        "conditions": []
    }

    if not path.is_file():
        return result

    content = path.read_text(
        encoding="utf-8"
    )

    result["available"] = True

    result["sha256"] = hashlib.sha256(
        content.encode()
    ).hexdigest()

    tree = ast.parse(content)

    markers = [
        "MARKET_COVERAGE_OPTIMIZATION_V3",
        "STANDARD_ANALYSIS_PRIORITY_V4",
        "MARKET_VALIDATION_DIAGNOSTICS_V5",
        "MARKET_API_TRANSIENT_RETRY_V6",
        "SHARED_BROWSER_LOCK_WAIT_V1"
    ]

    result["markers"] = [
        m for m in markers if m in content
    ]

    keywords = (
        "symbolIsin",
        "marketUnit",
        "market_unit",
        "last_selected",
        "lastSelected",
        "selection_epoch",
        "MISSING_RETRY",
        "stateCode",
        "bestBuyPrice",
        "bestSellPrice",
        "tradeValue",
        "lastPrice",
        "HISTORY_ONLY_LIMIT",
        "quote_reason",
        "selected_ids",
        "standard_ids",
        "history_ready"
    )

    for node in ast.walk(tree):

        if isinstance(
            node, (ast.If, ast.While)
        ):

            condition = ast.unparse(node.test)

            if any(
                key in condition
                for key in keywords
            ):

                result["conditions"].append({
                    "line": node.lineno,
                    "condition": condition[:500]
                })

    result["conditions"].sort(
        key=lambda x: x["line"]
    )

    return result


section("01 - PREFLIGHT")

print("VERSION:", VERSION)

print(
    "IRAN_TIME:",
    NOW.astimezone(IRAN).isoformat()
)

print("MARKET_DATABASE_MODE: READ_ONLY")
print("RESEARCH_DATABASE_MODE: READ_ONLY")
print("EXTERNAL_API_REQUESTS: ZERO")
print("SCANNER_RESTART: NONE")

src = connect(MARKET)
res = connect(RESEARCH)

require(
    src,
    "market_universe",
    {
        "isin", "symbol",
        "asset_group", "market_unit",
        "price_irr", "trade_value_irr",
        "last_seen_at", "analysis_status"
    }
)

require(
    src,
    "daily_candles",
    {
        "isin", "adjusted", "candle_time"
    }
)

require(
    src,
    "global_symbol_analysis",
    {"isin"}
)

require(
    res,
    "historical_analysis",
    {"isin", "status"}
)

print("DATABASE_CONTRACT: PASS")


section("02 - CONSISTENT MARKET SNAPSHOT")

src.execute("BEGIN")

try:

    inventory_columns = columns(
        src, "market_universe"
    )

    extra_columns = []

    for key in [
        "company",
        "payload_json",
        "first_seen_at",
        "last_seen_run"
    ]:

        if key in inventory_columns:
            extra_columns.append(key)

    selected_columns = [
        "isin", "symbol",
        "asset_group", "market_unit",
        "price_irr", "trade_value_irr",
        "last_seen_at", "analysis_status"
    ] + extra_columns

    inventory = {
        r["isin"]: dict(r)
        for r in src.execute(
            "SELECT "
            + ", ".join(selected_columns)
            + " FROM market_universe"
        )
    }

    histories = {
        r["isin"]: integer(r["n"])
        for r in src.execute("""
            SELECT isin, COUNT(*) AS n
            FROM daily_candles
            WHERE adjusted = 1
            GROUP BY isin
        """)
    }

    standard = {
        r["isin"]
        for r in src.execute("""
            SELECT isin
            FROM global_symbol_analysis
        """)
    }

    batch_state = {
        r["isin"]: r
        for r in optional(
            src,
            "market_batch_state",
            {
                "isin",
                "selection_count",
                "last_selected_at"
            },
            """
            SELECT isin,
                   selection_count,
                   last_selected_at
            FROM market_batch_state
            """
        )
    }

    batch_history = {
        r["isin"]: r
        for r in optional(
            src,
            "market_batch_history",
            {
                "isin",
                "run_id",
                "selected_at"
            },
            """
            SELECT isin,
                   COUNT(*) AS selections,
                   MAX(selected_at) AS last_selection
            FROM market_batch_history
            GROUP BY isin
            """
        )
    }

    extended = {
        r["isin"]: r
        for r in optional(
            src,
            "extended_asset_state",
            {
                "isin",
                "status",
                "last_attempt_at"
            },
            """
            SELECT isin,
                   status,
                   last_attempt_at
            FROM extended_asset_state
            """
        )
    }

finally:

    src.rollback()

universe = set(inventory)

standard &= universe

if not universe:

    raise RuntimeError("EMPTY_UNIVERSE")

print("UNIVERSE:", len(universe))
print("STANDARD:", len(standard))

print(
    "HISTORY_READY:",
    sum(
        histories.get(i, 0) >= MIN_HISTORY
        for i in universe
    )
)


section("03 - V9 RESEARCH SNAPSHOT")

res.execute("BEGIN")

try:

    research = {
        r["isin"]
        for r in res.execute("""
            SELECT isin
            FROM historical_analysis
            WHERE status = 'VALID'
        """)
    }

    research_generated_at = None

    if {
        "key", "value"
    } <= columns(res, "research_meta"):

        meta = res.execute("""
            SELECT value
            FROM research_meta
            WHERE key = 'summary'
        """).fetchone()

        if meta:

            data = decode(meta[0]) or {}

            research_generated_at = (
                data.get("generated_at")
            )

finally:

    res.rollback()
    res.close()

research &= universe

covered = standard | research
gaps = universe - covered

print("RESEARCH_VALID:", len(research))
print("COMBINED_COVERED:", len(covered))
print("GAP:", len(gaps))

print(
    "RAW_COVERAGE_PERCENT:",
    percent(len(covered), len(universe))
)

print(
    "RESEARCH_SNAPSHOT:",
    research_generated_at
)


section("04 - LOAD PREVIOUS 301 UNKNOWN SYMBOLS")

baseline_unknown = set()

baseline_available = False

if BASELINE_REPORT.is_file():

    baseline_data = decode(
        BASELINE_REPORT.read_text(
            encoding="utf-8"
        )
    )

    if isinstance(baseline_data, dict):

        baseline_available = True

        for row in baseline_data.get(
            "symbols", []
        ):

            if (
                row.get("primary_cause")
                == "UNKNOWN"
                and row.get("isin")
            ):

                baseline_unknown.add(
                    row["isin"]
                )

print(
    "BASELINE_REPORT_AVAILABLE:",
    baseline_available
)

print(
    "BASELINE_UNKNOWN:",
    len(baseline_unknown)
)

print(
    "BASELINE_UNKNOWN_NOW_COVERED:",
    len(baseline_unknown & covered)
)

print(
    "BASELINE_UNKNOWN_STILL_IN_GAP:",
    len(baseline_unknown & gaps)
)

print(
    "BASELINE_UNKNOWN_NOT_IN_UNIVERSE:",
    len(baseline_unknown - universe)
)


section("05 - STRICT ISIN MATCHING")

# Only suffix 3 -> suffix 1 is proposed here.
# All other suffixes remain independent.
#
# Even a strict match is a normalization
# candidate, not an officially verified alias.

matches = {}
match_rejections = collections.Counter()
related_candidates = []

for isin in sorted(universe):

    row = inventory[isin]

    if not ISIN_PATTERN.fullmatch(isin):

        match_rejections["INVALID_ISIN_FORMAT"] += 1
        continue

    if not isin.endswith("3"):
        continue

    parent_isin = isin[:-1] + "1"

    parent = inventory.get(parent_isin)

    if not parent:

        match_rejections["MAIN_ISIN_NOT_FOUND"] += 1
        continue

    symbol = normalize_text(
        row["symbol"]
    )

    parent_symbol = normalize_text(
        parent["symbol"]
    )

    checks = {
        "shared_isin_prefix": True,
        "symbol_suffix_matches": (
            symbol == parent_symbol + "3"
            and bool(parent_symbol)
        ),
        "same_asset_group": (
            row["asset_group"]
            == parent["asset_group"]
            == "EQUITY"
        ),
        "same_market_unit": (
            integer(row["market_unit"], -1)
            == integer(parent["market_unit"], -2)
            == 1
        )
    }

    company = normalize_text(
        row.get("company")
    )

    parent_company = normalize_text(
        parent.get("company")
    )

    company_match = None

    if company and parent_company:

        company_match = (
            company == parent_company
        )

    accepted = (
        all(checks.values())
        and company_match is not False
    )

    confidence = (
        "HIGH_HEURISTIC"
        if accepted and company_match is True
        else "MEDIUM_HEURISTIC"
        if accepted
        else "REVIEW_REQUIRED"
    )

    item = {
        "isin": isin,
        "symbol": row["symbol"],
        "candidate_main_isin": parent_isin,
        "candidate_main_symbol": parent["symbol"],
        "confidence": confidence,
        "checks": checks,
        "company_match": company_match,
        "history_on_secondary": histories.get(
            isin, 0
        ),
        "history_on_main": histories.get(
            parent_isin, 0
        ),
        "secondary_covered": isin in covered,
        "main_covered": parent_isin in covered,
        "official_relationship_verified": False
    }

    related_candidates.append(item)

    if accepted:

        matches[isin] = item

    else:

        for key, value in checks.items():

            if not value:
                match_rejections[key] += 1

        if company_match is False:

            match_rejections[
                "COMPANY_MISMATCH"
            ] += 1

print(
    "RELATED_ISIN_CANDIDATES:",
    len(related_candidates)
)

print(
    "STRICT_HEURISTIC_MATCHES:",
    len(matches)
)

print(
    "HIGH_CONFIDENCE:",
    sum(
        m["confidence"] == "HIGH_HEURISTIC"
        for m in matches.values()
    )
)

print(
    "MEDIUM_CONFIDENCE:",
    sum(
        m["confidence"] == "MEDIUM_HEURISTIC"
        for m in matches.values()
    )
)

print(
    "GAP_SECONDARY_MATCHES:",
    len(gaps & set(matches))
)

print(
    "GAP_SECONDARY_WITH_COVERED_MAIN:",
    sum(
        i in gaps and m["main_covered"]
        for i, m in matches.items()
    )
)

show_counts(match_rejections)


section("06 - SCANNER SOURCE AUDIT")

source_results = []

for path in [SELECTOR, SCANNER]:

    try:

        audit = source_audit(path)
        source_results.append(audit)

        print("\nFILE:", path)

        print(
            "AVAILABLE:",
            audit["available"]
        )

        print(
            "MARKERS:",
            audit["markers"]
        )

        print(
            "RELEVANT_CONDITIONS:",
            len(audit["conditions"])
        )

        for item in audit["conditions"][:50]:

            print(
                "LINE",
                item["line"],
                "|",
                item["condition"]
            )

    except Exception as exc:

        print(
            "SOURCE_AUDIT_FAILED:",
            type(exc).__name__
        )


section("07 - RAW SCAN REPORT STRUCTURE")

evidence = collections.defaultdict(list)

scan_keys = collections.Counter()

raw_parsed = 0
raw_examined = 0

run_columns = columns(
    src, "scan_runs"
)

if {
    "run_id",
    "generated_at",
    "raw_json"
} <= run_columns:

    records = src.execute("""
        SELECT run_id,
               generated_at,
               raw_json
        FROM scan_runs
        ORDER BY generated_at DESC
        LIMIT ?
    """, (MAX_SCAN_RUNS,))

    for row in records:

        raw_examined += 1

        data = decode(row["raw_json"])

        if not isinstance(data, (dict, list)):
            continue

        raw_parsed += 1

        if isinstance(data, dict):

            scan_keys.update(
                str(k) for k in data.keys()
            )

        seen = set()

        for isin, reason in find_evidence(data):

            key = (isin, reason)

            if key in seen:
                continue

            seen.add(key)

            if isin not in gaps:
                continue

            evidence[isin].append({
                "source": "SCAN_RUN",
                "reason": reason,
                "run_id": row["run_id"],
                "time": row["generated_at"]
            })

src.close()

print("SCAN_RUNS_EXAMINED:", raw_examined)
print("SCAN_RUNS_PARSED:", raw_parsed)

print("TOP_LEVEL_REPORT_KEYS:")

show_counts(scan_keys)

print(
    "GAPS_WITH_SCAN_EVIDENCE:",
    len(evidence)
)


section("08 - JOURNAL SYMBOL EVIDENCE")

journal_available = False
journal_matched = 0

try:

    process = subprocess.run(
        [
            "journalctl",
            "-u", "mofid-market.service",
            "--since", "72 hours ago",
            "-n", "50000",
            "--no-pager",
            "-o", "short-iso"
        ],
        capture_output=True,
        text=True,
        timeout=25
    )

    if process.returncode == 0:

        journal_available = True

        for line in process.stdout.splitlines():

            if not any(
                tag in line
                for tag in [
                    "STANDARD_VALIDATION_SKIP",
                    "STANDARD_QUOTE_GATE",
                    "HISTORY_ONLY_SAVED",
                    "SYMBOL_SKIP",
                    "HISTORY_ERROR"
                ]
            ):

                continue

            reason = safe_reason(line)

            if not reason:
                continue

            ids = set(
                ISIN_IN_TEXT.findall(line)
            )

            # Avoid attaching an ambiguous
            # multi-symbol event to one symbol.

            if len(ids) != 1:
                continue

            isin = next(iter(ids))

            if isin not in gaps:
                continue

            journal_matched += 1

            evidence[isin].append({
                "source": "JOURNAL",
                "reason": reason,
                "time": line.split(" ", 1)[0]
            })

except Exception as exc:

    print(
        "JOURNAL_READ_ERROR:",
        type(exc).__name__
    )

print("JOURNAL_AVAILABLE:", journal_available)
print("MATCHED_JOURNAL_EVENTS:", journal_matched)

print(
    "GAPS_WITH_ANY_REASON_EVIDENCE:",
    len(evidence)
)

reason_totals = collections.Counter()

for events in evidence.values():

    reason_totals.update(
        e["reason"] for e in events
    )

show_counts(reason_totals)


section("09 - DIAGNOSE EVERY COVERAGE GAP")

gap_results = []

causes = collections.Counter()

baseline_causes = collections.Counter()

asset_groups = collections.Counter()

selection_evidence = bool(
    batch_state or batch_history
)

for isin in sorted(gaps):

    row = inventory[isin]

    state = batch_state.get(isin, {})
    history = batch_history.get(isin, {})
    ext = extended.get(isin, {})

    selection_count = max(
        integer(state.get("selection_count")),
        integer(history.get("selections"))
    )

    price = number(
        row.get("price_irr")
    )

    value = number(
        row.get("trade_value_irr")
    )

    unit = integer(
        row.get("market_unit"), -1
    )

    group = str(
        row.get("asset_group")
        or "UNCLASSIFIED"
    )

    events = evidence.get(isin, [])

    event_reasons = collections.Counter(
        e["reason"] for e in events
    )

    last_seen = row.get("last_seen_at")

    relation = matches.get(isin)

    count = histories.get(isin, 0)

    facts = []

    if selection_count:

        facts.append(
            "SELECTION_RECORD_EXISTS"
        )

    elif selection_evidence:

        facts.append(
            "NO_SELECTION_RECORD_FOUND"
        )

    else:

        facts.append(
            "SELECTION_EVIDENCE_UNAVAILABLE"
        )

    if price is None or price <= 0:

        facts.append(
            "NON_POSITIVE_OR_MISSING_STORED_PRICE"
        )

    if value is None or value <= 0:

        facts.append(
            "NON_POSITIVE_OR_MISSING_STORED_VALUE"
        )

    if unit not in KNOWN_GROUPS:

        facts.append(
            "OUTSIDE_KNOWN_SELECTOR_UNIT_SET"
        )

    if group.startswith("UNCLASSIFIED"):

        facts.append(
            "UNCLASSIFIED_ASSET"
        )

    if ext.get("status"):

        facts.append(
            "EXTENDED:" + str(ext["status"])
        )

    # Classifications are deliberately
    # conservative, and do not claim causality
    # for an unobserved historical execution.

    if count >= MIN_HISTORY:

        cause = "LOCAL_RESEARCH_PENDING"

    elif (
        relation
        and relation["main_covered"]
    ):

        cause = (
            "POSSIBLE_SECONDARY_WITH_COVERED_MAIN"
        )

    elif relation:

        cause = (
            "POSSIBLE_SECONDARY_MAIN_NOT_COVERED"
        )

    elif (
        unit not in KNOWN_GROUPS
        or group.startswith("UNCLASSIFIED")
    ):

        cause = "ASSET_CLASS_REVIEW"

    elif (
        ext.get("status")
        == "HISTORY_UNAVAILABLE"
    ):

        cause = "EXTENDED_HISTORY_UNAVAILABLE"

    elif event_reasons:

        if len(event_reasons) == 1:

            cause = (
                "RECORDED:"
                + next(iter(event_reasons))
            )

        else:

            cause = "MULTIPLE_RECORDED_SKIP_REASONS"

    elif count > 0:

        cause = "PARTIAL_HISTORY"

    elif selection_count:

        if (
            price is None
            or price <= 0
            or value is None
            or value <= 0
        ):

            cause = (
                "SELECTED_BEFORE_STORED_MARKET"
                "_ELIGIBILITY_LOW"
            )

        else:

            cause = (
                "SELECTED_BEFORE_NO_OUTCOME_EVIDENCE"
            )

    elif selection_evidence:

        if (
            price is None
            or price <= 0
            or value is None
            or value <= 0
        ):

            cause = (
                "NO_SELECTION_RECORD_STORED"
                "_ELIGIBILITY_LOW"
            )

        else:

            cause = (
                "NO_SELECTION_RECORD"
                "_PRIORITY_REVIEW"
            )

    else:

        cause = "UNKNOWN"

    selection_review = (
        cause in {
            "NO_SELECTION_RECORD_PRIORITY_REVIEW",
            "SELECTED_BEFORE_NO_OUTCOME_EVIDENCE"
        }
    )

    result = {
        "isin": isin,
        "symbol": row["symbol"],
        "asset_group": group,
        "market_unit": unit,
        "classification": cause,
        "adjusted_candles": count,
        "last_seen_at": last_seen,
        "selection_count": selection_count,
        "last_selection": (
            state.get("last_selected_at")
            or history.get("last_selection")
        ),
        "stored_price_irr": price,
        "stored_trade_value_irr": value,
        "inventory_status": row["analysis_status"],
        "extended_status": ext.get("status"),
        "baseline_unknown": (
            isin in baseline_unknown
        ),
        "related_instrument": relation,
        "evidence": facts,
        "reason_counts": dict(event_reasons),
        "recorded_events": events[-30:],
        "selection_review_candidate": (
            selection_review
        ),
        "api_recoverability_verified": False,
        "live_eligibility_verified": False
    }

    causes[cause] += 1
    asset_groups[group] += 1

    if isin in baseline_unknown:

        baseline_causes[cause] += 1

    gap_results.append(result)

assert len(gap_results) == len(gaps)

print("CLASSIFIED:", len(gap_results))

show_counts(causes, len(gaps))


section("10 - RECLASSIFY ORIGINAL UNKNOWN GROUP")

if baseline_available:

    show_counts(
        baseline_causes,
        sum(baseline_causes.values())
    )

else:

    print(
        "ORIGINAL_301_SET_UNAVAILABLE"
    )

    print(
        "CURRENT_GAPS_ANALYZED_INSTEAD"
    )

print(
    "BASELINE_UNKNOWN_WITH_RECORDED_REASON:",
    sum(
        i in evidence
        for i in baseline_unknown & gaps
    )
)

print(
    "BASELINE_UNKNOWN_WITH_SELECTION_RECORD:",
    sum(
        r["baseline_unknown"]
        and r["selection_count"] > 0
        for r in gap_results
    )
)


section("11 - COVERAGE WITHOUT DOUBLE COUNTING")

def normalized_coverage(allowed_confidence):

    mapping = {
        isin: isin
        for isin in universe
    }

    for isin, item in matches.items():

        if (
            item["confidence"]
            in allowed_confidence
        ):

            mapping[isin] = (
                item["candidate_main_isin"]
            )

    assets = set(mapping.values())

    # Conservative measurement:
    # Coverage requires the proposed main
    # instrument itself to be covered.

    canonical_covered = assets & covered

    # Family coverage is shown separately.
    # This does not substitute secondary
    # candles into a primary instrument.

    family_covered = {
        mapping[i] for i in covered
    }

    return {
        "instrument_count": len(universe),
        "proposed_asset_count": len(assets),
        "proposed_secondary_count": (
            len(universe) - len(assets)
        ),
        "canonical_covered": len(
            canonical_covered
        ),
        "canonical_coverage_percent": percent(
            len(canonical_covered),
            len(assets)
        ),
        "family_covered": len(family_covered),
        "family_coverage_percent": percent(
            len(family_covered),
            len(assets)
        ),
        "remaining_canonical": (
            len(assets)
            - len(canonical_covered)
        ),
        "relationship_verified": False
    }


high_scenario = normalized_coverage({
    "HIGH_HEURISTIC"
})

extended_scenario = normalized_coverage({
    "HIGH_HEURISTIC",
    "MEDIUM_HEURISTIC"
})

raw_coverage = {
    "instrument_count": len(universe),
    "covered": len(covered),
    "remaining": len(gaps),
    "coverage_percent": percent(
        len(covered),
        len(universe)
    )
}

print(
    "RAW_CONFIRMED:",
    json.dumps(raw_coverage)
)

print(
    "HIGH_CONFIDENCE_SCENARIO:",
    json.dumps(high_scenario)
)

print(
    "EXTENDED_HEURISTIC_SCENARIO:",
    json.dumps(extended_scenario)
)

print(
    "OFFICIAL_NORMALIZED_COVERAGE:",
    "NOT_VERIFIED"
)


section("12 - COVERAGE BY ASSET GROUP")

group_inventory = collections.Counter()
group_covered = collections.Counter()

for isin, row in inventory.items():

    group = str(
        row["asset_group"] or "UNCLASSIFIED"
    )

    group_inventory[group] += 1

    if isin in covered:
        group_covered[group] += 1

group_report = []

for group, total in group_inventory.most_common():

    analyzed = group_covered[group]

    item = {
        "asset_group": group,
        "total": total,
        "covered": analyzed,
        "remaining": total - analyzed,
        "coverage_percent": percent(
            analyzed, total
        )
    }

    group_report.append(item)

    print(
        f"{group:<32}",
        f"{analyzed:>5}/{total:<5}",
        f"{item['coverage_percent']:>7.2f}%"
    )


section("13 - TOP SECONDARY MATCHES")

display_matches = sorted(
    matches.values(),
    key=lambda x: (
        not x["main_covered"],
        x["confidence"] != "HIGH_HEURISTIC",
        x["symbol"]
    )
)

for m in display_matches[:40]:

    print(
        m["symbol"],
        "| MAIN:", m["candidate_main_symbol"],
        "| CONFIDENCE:", m["confidence"],
        "| MAIN_HISTORY:", m["history_on_main"],
        "| SECONDARY_HISTORY:",
        m["history_on_secondary"]
    )


section("14 - RECOVERY PRIORITY REVIEW")

recovery = [
    r for r in gap_results
    if r["selection_review_candidate"]
]

recovery.sort(
    key=lambda r: (
        -(
            r["stored_trade_value_irr"] or 0
        ),
        r["isin"]
    )
)

print(
    "SELECTION_REVIEW_CANDIDATES:",
    len(recovery)
)

print(
    "LOCAL_RESEARCH_PENDING:",
    causes["LOCAL_RESEARCH_PENDING"]
)

print(
    "ASSET_CLASS_REVIEW:",
    causes["ASSET_CLASS_REVIEW"]
)

print(
    "POSSIBLE_SECONDARY_WITH_COVERED_MAIN:",
    causes[
        "POSSIBLE_SECONDARY_WITH_COVERED_MAIN"
    ]
)

for i, row in enumerate(
    recovery[:30], 1
):

    print(
        f"{i:02d}.",
        row["symbol"],
        "| ISIN:", row["isin"],
        "| SELECTIONS:", row["selection_count"],
        "| CLASS:", row["classification"],
        "| STORED_VALUE:",
        row["stored_trade_value_irr"]
    )


section("15 - PROPOSED ASSET CLASS REVIEW")

mapping_review = []

for row in gap_results:

    if (
        row["classification"]
        != "ASSET_CLASS_REVIEW"
    ):

        continue

    symbol = normalize_text(
        row["symbol"]
    )

    proposal = "UNRESOLVED"

    if symbol.startswith("اخزا"):

        proposal = (
            "POSSIBLE_TREASURY_DEBT"
        )

    elif symbol.startswith("اراد"):

        proposal = (
            "POSSIBLE_GOVERNMENT_DEBT"
        )

    elif symbol.startswith("گام"):

        proposal = (
            "POSSIBLE_GAM_DEBT_INSTRUMENT"
        )

    mapping_review.append({
        "isin": row["isin"],
        "symbol": row["symbol"],
        "market_unit": row["market_unit"],
        "existing_asset_group": (
            row["asset_group"]
        ),
        "suggested_classification": proposal,
        "verified": False
    })

show_counts(collections.Counter(
    r["suggested_classification"]
    for r in mapping_review
))

print(
    "ASSET_MAPPING_MODIFIED: NO"
)


section("16 - WRITE INDEPENDENT REPORT")

summary = {
    "status": "SUCCESS",
    "version": VERSION,
    "generated_at": NOW.isoformat(),
    "research_snapshot": research_generated_at,
    "raw_coverage": raw_coverage,
    "high_confidence_scenario": high_scenario,
    "extended_heuristic_scenario": (
        extended_scenario
    ),
    "strict_secondary_matches": len(matches),
    "gap_secondary_matches": len(
        gaps & set(matches)
    ),
    "gap_classifications": dict(causes),
    "baseline_available": baseline_available,
    "baseline_unknown": len(baseline_unknown),
    "baseline_unknown_still_in_gap": len(
        baseline_unknown & gaps
    ),
    "baseline_unknown_now_covered": len(
        baseline_unknown & covered
    ),
    "baseline_unknown_reclassified": dict(
        baseline_causes
    ),
    "scan_runs_examined": raw_examined,
    "scan_runs_parsed": raw_parsed,
    "journal_available": journal_available,
    "matched_journal_events": journal_matched,
    "gaps_with_recorded_reason": len(evidence),
    "selection_review_candidates": len(recovery),
    "asset_class_review": len(mapping_review),
    "official_normalized_coverage_verified": False,
    "api_recoverability_verified": False,
    "external_api_requests": 0,
    "market_database_modified": False,
    "research_database_modified": False,
    "scanner_source_modified": False,
    "services_restarted": False,
    "duration_seconds": round(
        time.monotonic() - STARTED, 2
    ),
    "limitations": [
        "ISIN relationships are heuristic only",
        "Suffix 3 to suffix 1 matching is provisional",
        "No history is copied between instruments",
        "No universe records are removed",
        "Stored prices do not establish live eligibility",
        "Historical selection evidence is incomplete",
        "Source audit is not execution tracing",
        "Recorded reasons may not describe current state",
        "Market and research snapshots may differ in time",
        "Asset-class suggestions require verification",
        "Normalized coverage is a scenario, not an official count"
    ]
}

payload = {
    "summary": summary,
    "asset_group_coverage": group_report,
    "related_instrument_candidates": (
        related_candidates
    ),
    "accepted_heuristic_matches": list(
        matches.values()
    ),
    "gap_symbols": gap_results,
    "selection_review_candidates": recovery,
    "asset_mapping_review": mapping_review,
    "source_audit": source_results
}

filename = STATE / (
    "universe-v92-"
    + NOW.strftime("%Y%m%d-%H%M%S-%f")
    + ".json"
)

latest = STATE / "latest.json"

temporary = STATE / (
    ".latest-" + str(os.getpid()) + ".tmp"
)

serialized = json.dumps(
    payload,
    ensure_ascii=False,
    indent=2,
    allow_nan=False
)

for path in [filename, temporary]:

    fd = os.open(
        path,
        os.O_WRONLY |
        os.O_CREAT |
        os.O_EXCL |
        os.O_NOFOLLOW,
        0o600
    )

    with os.fdopen(
        fd, "w", encoding="utf-8"
    ) as f:

        f.write(serialized)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())

os.replace(temporary, latest)

print("REPORT:", filename)
print("LATEST_REPORT:", latest)

print(
    "REPORT_SIZE_BYTES:",
    filename.stat().st_size
)


section("17 - FINAL SUMMARY")

print(json.dumps(
    summary,
    ensure_ascii=False,
    indent=2
))

print("\nV92_DIAGNOSTICS: SUCCESS")
print("EXTERNAL_API_REQUESTS: ZERO")
print("MARKET_DATABASE_MODIFIED: NO")
print("RESEARCH_DATABASE_MODIFIED: NO")
print("UNIVERSE_RECORDS_DELETED: ZERO")
print("HISTORY_COPIED_BETWEEN_SYMBOLS: NO")
print("SCANNER_SOURCE_MODIFIED: NO")
print("TRADING_RANKINGS_MODIFIED: NO")
print("SCANNER_STOP: NONE")
print("SERVICE_RESTART: NONE")

