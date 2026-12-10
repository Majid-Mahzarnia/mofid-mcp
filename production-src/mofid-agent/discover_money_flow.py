import os
import re
import json

from pathlib import Path
from collections import Counter, defaultdict

os.umask(0o077)

HOME = Path.home()
MARKET = HOME / "market"

PATTERNS = {
    "CLIENT_TYPE": re.compile(
        r"client.?type|client.?stat",
        re.I
    ),
    "MONEY_FLOW": re.compile(
        r"money.?flow|cash.?flow|real.?money",
        re.I
    ),
    "INDIVIDUAL": re.compile(
        r"individual|retail|natural.?person|"
        r"real.?buy|real.?sell|"
        r"real.?person|haghighi",
        re.I
    ),
    "INSTITUTIONAL": re.compile(
        r"institutional|legal.?person|"
        r"legal.?buy|legal.?sell|hoghoghi",
        re.I
    ),
    "BUY_SELL": re.compile(
        r"buy.?count|sell.?count|"
        r"buy.?volume|sell.?volume|"
        r"buy.?value|sell.?value|"
        r"buy.?number|sell.?number",
        re.I
    ),
    "TRADE_VOLUME": re.compile(
        r"total.?trade.?volume|"
        r"average.?volume|"
        r"trade.?quantity|"
        r"traded.?volume",
        re.I
    )
}

matches = defaultdict(dict)
endpoint_candidates = defaultdict(set)
inventory = Counter()

def categories(value):

    return [
        name for name, pattern in PATTERNS.items()
        if pattern.search(str(value))
    ]

def inspect(value, source, location="", depth=0):

    if depth > 20:
        return

    if isinstance(value, dict):

        for key, child in value.items():

            key = str(key)

            current = (
                location + "." + key
                if location else key
            )

            for category in categories(key):

                identity = key + ":" + type(child).__name__

                matches[category].setdefault(
                    identity,
                    {
                        "field": key,
                        "type": type(child).__name__,
                        "source": source,
                        "path": current
                    }
                )

            if isinstance(child, str):

                if (
                    child.startswith(
                        "/apigateway/api/"
                    )
                    or child.startswith(
                        "https://mofidonline.com/apigateway/"
                    )
                ):

                    endpoint = child.split("?")[0]

                    for category in categories(endpoint):

                        endpoint_candidates[
                            category
                        ].add(endpoint)

            if isinstance(child, (dict, list)):

                inspect(
                    child,
                    source,
                    current,
                    depth + 1
                )

    elif isinstance(value, list):

        for child in value[:200]:

            inspect(
                child,
                source,
                location + "[]",
                depth + 1
            )

print("========== DISCOVER SAVED MARKET DATA ==========")

files = sorted(MARKET.rglob("*.json"))

errors = 0

for file in files:

    try:

        data = json.loads(
            file.read_text(encoding="utf-8")
        )

        inspect(
            data,
            str(file.relative_to(MARKET))
        )

        inventory["json_files"] += 1

    except (ValueError, OSError):

        errors += 1

print("JSON_FILES_SCANNED:", inventory["json_files"])

print("\n========== DISCOVER LOCAL JAVASCRIPT ==========")

js_files = sorted(
    MARKET.rglob("*.js")
)

for file in js_files:

    try:

        if file.stat().st_size > 30 * 1024 * 1024:
            continue

        content = file.read_text(
            encoding="utf-8",
            errors="replace"
        )

        inventory["javascript_files"] += 1

        candidates = re.findall(
            r"""["']((?:/apigateway/api/|Rlc/)[A-Za-z0-9_/\-]+)["']""",
            content
        )

        for endpoint in candidates:

            for category in categories(endpoint):

                endpoint_candidates[
                    category
                ].add(endpoint)

    except OSError:

        errors += 1

print(
    "JAVASCRIPT_FILES_SCANNED:",
    inventory["javascript_files"]
)

print("\n========== FIELD DISCOVERY ==========")

for category in PATTERNS:

    fields = matches.get(category, {})

    print(
        "\nCATEGORY:",
        category,
        "FIELDS:",
        len(fields)
    )

    for item in sorted(
        fields.values(),
        key=lambda x: x["field"]
    ):

        print(
            "FIELD:", item["field"],
            "| TYPE:", item["type"],
            "| SOURCE:", item["source"],
            "| PATH:", item["path"]
        )

print("\n========== ENDPOINT CANDIDATES ==========")

for category, endpoints in sorted(
    endpoint_candidates.items()
):

    for endpoint in sorted(endpoints):

        print(category, ":", endpoint)

result = {
    "fields": {
        category: list(items.values())
        for category, items in matches.items()
    },
    "endpoint_candidates": {
        category: sorted(items)
        for category, items in endpoint_candidates.items()
    },
    "inventory": dict(inventory),
    "read_errors": errors
}

destination = MARKET / "money-flow-discovery.json"

temporary = destination.with_suffix(".tmp")

temporary.write_text(
    json.dumps(
        result,
        ensure_ascii=False,
        indent=2
    ),
    encoding="utf-8"
)

temporary.chmod(0o600)
temporary.replace(destination)

print("\n========== FINAL RESULT ==========")
print("READ_ERRORS:", errors)
print("EXTERNAL_REQUESTS: NONE")
print("BROWSER_SESSION_USED: NO")
print("RUNNING_SCANNER_INTERRUPTED: NO")
print("DATABASE_CHANGES: NONE")
print("STATUS: DISCOVERY_COMPLETED")

