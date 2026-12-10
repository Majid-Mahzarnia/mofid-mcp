import os
import re
import json
import fcntl

from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit
from collections import Counter

from playwright.sync_api import sync_playwright

os.umask(0o077)

HOME = Path.home()

PROFILE = HOME / "snap/chromium/common/mofid-auth"

LOCK = HOME / "refresh/worker.lock"

BASE = "https://tg.mofidonline.com"

RUN_ID = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S"
)

OUTPUT = HOME / "market/money-flow" / RUN_ID

OUTPUT.mkdir(
    parents=True,
    mode=0o700,
    exist_ok=True
)

LABELS = [
    "سرانه خرید حقیقی",
    "سرانه فروش حقیقی",
    "قدرت خریدار به فروشنده",
    "ورود پول حقیقی",
    "حقیقی",
    "حقوقی"
]

HOSTS = {
    "mofidonline.com",
    "tg.mofidonline.com"
}

FIELD_PATTERN = re.compile(
    r"client|individual|institutional|"
    r"retail|natural|legal|"
    r"real|buy|sell|"
    r"volume|quantity|"
    r"count|power|money|flow",
    re.I
)

PRIVATE_PATTERN = re.compile(
    r"password|token|credential|"
    r"authorization|cookie|"
    r"account|customer|national|"
    r"portfolio|balance|otp|"
    r"email|phone|mobile|session|"
    r"username|userid",
    re.I
)

PUBLIC_API = re.compile(
    r"^/apigateway/api/v\d+/"
    r"(Rlc|charts|Symbols)/",
    re.I
)

requests = Counter()
socket_sources = {}
socket_frames = Counter()
socket_fields = {}
dom_results = {}
api_fields = {}
errors = Counter()

MAX_FRAME_SIZE = 2 * 1024 * 1024
MAX_FRAMES = 300


def safe_host(url):

    try:

        location = urlsplit(url)

        return (
            location.scheme in ("https", "wss")
            and location.hostname in HOSTS
            and location.port in (None, 443)
        )

    except ValueError:
        return False


def safe_source(url):

    location = urlsplit(url)

    return location.hostname + location.path


def inspect_fields(
    value,
    destination,
    source,
    path="",
    depth=0
):

    if depth > 12:
        return

    if isinstance(value, dict):

        for key, child in value.items():

            key = str(key)

            if PRIVATE_PATTERN.search(key):
                continue

            # Do not expose dynamic identifiers.
            if re.fullmatch(
                r"[A-Za-z0-9_-]{20,}",
                key
            ):
                continue

            current = (
                path + "." + key
                if path else key
            )

            if FIELD_PATTERN.search(key):

                identifier = (
                    source,
                    current
                )

                destination[identifier] = {
                    "source": source,
                    "field": key,
                    "path": current,
                    "type": type(child).__name__
                }

            if isinstance(child, (dict, list)):

                inspect_fields(
                    child,
                    destination,
                    source,
                    current,
                    depth + 1
                )

    elif isinstance(value, list):

        for item in value[:20]:

            inspect_fields(
                item,
                destination,
                source,
                path + "[]",
                depth + 1
            )


def capture_request(request):

    if not safe_host(request.url):
        return

    location = urlsplit(request.url)

    if not PUBLIC_API.match(location.path):
        return

    if PRIVATE_PATTERN.search(location.path):
        return

    if request.resource_type not in (
        "fetch",
        "xhr"
    ):
        return

    requests[
        request.method + " " +
        safe_source(request.url)
    ] += 1


def capture_response(response):

    if not safe_host(response.url):
        return

    location = urlsplit(response.url)

    if not PUBLIC_API.match(location.path):
        return

    if PRIVATE_PATTERN.search(location.path):
        return

    if response.status != 200:
        return

    if response.request.resource_type not in (
        "fetch",
        "xhr"
    ):
        return

    content_type = response.headers.get(
        "content-type", ""
    ).lower()

    if "json" not in content_type:
        return

    try:

        size = response.headers.get(
            "content-length"
        )

        if size and int(size) > MAX_FRAME_SIZE:
            return

        body = response.body()

        if len(body) > MAX_FRAME_SIZE:
            return

        data = json.loads(body)

        inspect_fields(
            data,
            api_fields,
            safe_source(response.url)
        )

    except Exception as exc:

        errors[type(exc).__name__] += 1


def websocket_created(event):

    url = event.get("url", "")

    if not safe_host(url):
        return

    source = safe_source(url)

    if PRIVATE_PATTERN.search(source):
        return

    request_id = event.get("requestId")

    if request_id:

        socket_sources[
            request_id
        ] = source


def websocket_frame(event):

    request_id = event.get("requestId")

    source = socket_sources.get(request_id)

    if not source:
        return

    if socket_frames[source] >= MAX_FRAMES:
        return

    socket_frames[source] += 1

    response = event.get("response", {})

    if response.get("opcode") != 1:
        return

    payload = response.get("payloadData", "")

    if not isinstance(payload, str):
        return

    if len(payload) > MAX_FRAME_SIZE:
        return

    for part in payload.split("\x1e"):

        if not part.strip():
            continue

        try:

            data = json.loads(part)

            inspect_fields(
                data,
                socket_fields,
                source
            )

        except ValueError:
            continue


def inspect_dom(page):

    result = {}

    for label in LABELS:

        matches = page.get_by_text(
            label,
            exact=True
        )

        entries = []

        for element in matches.all()[:8]:

            try:

                if not element.is_visible():
                    continue

                details = element.evaluate(
                    """
                    el => {

                        const levels = [];
                        let node = el;

                        for (
                            let depth = 0;
                            node && depth < 4;
                            depth++, node = node.parentElement
                        ) {

                            if (
                                ['BODY','HTML','MAIN']
                                .includes(node.tagName)
                            ) break;

                            const text = (
                                node.innerText || ''
                            ).trim();

                            if (text.length > 180) break;

                            levels.push({
                                depth: depth,
                                tag: node.tagName,
                                classes: String(
                                    node.className || ''
                                ).slice(0,200),
                                text: text,
                                role: node.getAttribute('role'),
                                test_id: node.getAttribute(
                                    'data-testid'
                                )
                            });
                        }

                        return levels;
                    }
                    """
                )

                entries.append(details)

            except Exception as exc:

                errors[type(exc).__name__] += 1

        if entries:

            result[label] = entries

    return result


print("========== START TARGETED DISCOVERY ==========")
print("RUN_ID:", RUN_ID)

if not PROFILE.is_dir():
    raise RuntimeError("AUTH_PROFILE_MISSING")

with LOCK.open("a") as lock:

    try:

        fcntl.flock(
            lock,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

    except BlockingIOError:

        print("STATUS: BROWSER_BUSY")
        raise SystemExit(2)

    print("SHARED_BROWSER_LOCK: ACQUIRED")

    with sync_playwright() as p:

        context = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE),
            executable_path="/snap/bin/chromium",
            headless=True,
            chromium_sandbox=True,
            ignore_https_errors=False,
            accept_downloads=False,
            viewport={
                "width": 1600,
                "height": 1000
            },
            timeout=60000
        )

        try:

            context.on(
                "request",
                capture_request
            )

            context.on(
                "response",
                capture_response
            )

            page = context.new_page()

            cdp = context.new_cdp_session(page)

            cdp.send("Network.enable")

            cdp.on(
                "Network.webSocketCreated",
                websocket_created
            )

            cdp.on(
                "Network.webSocketFrameReceived",
                websocket_frame
            )

            print("CDP_NETWORK_MONITOR: ENABLED")

            response = page.goto(
                BASE + "/",
                wait_until="domcontentloaded",
                timeout=60000
            )

            if not safe_host(page.url):

                raise RuntimeError(
                    "AUTHENTICATION_REQUIRED"
                )

            if response and response.status in (
                401, 403, 429
            ):

                raise RuntimeError(
                    "ACCESS_RESTRICTED"
                )

            print(
                "PAGE_HTTP:",
                response.status if response else None
            )

            page.wait_for_timeout(15000)

            print(
                "\n========== MONEY FLOW DOM =========="
            )

            dom_results = inspect_dom(page)

            for label, entries in dom_results.items():

                print("\nLABEL:", label)

                for index, levels in enumerate(entries):

                    print("MATCH:", index + 1)

                    for item in levels:

                        print(
                            json.dumps(
                                item,
                                ensure_ascii=False
                            )
                        )

            print(
                "\n========== SECOND DOM SNAPSHOT =========="
            )

            page.wait_for_timeout(5000)

            second = inspect_dom(page)

            for label, entries in second.items():

                print(
                    "LABEL:",
                    label,
                    "| MATCHES:",
                    len(entries)
                )

            print(
                "DOM_CHANGED:",
                second != dom_results
            )

            page.close()

        finally:

            context.close()

    fcntl.flock(
        lock,
        fcntl.LOCK_UN
    )

print("\n========== MARKET API SOURCES ==========")

for source, count in sorted(requests.items()):

    print(count, source)

print("\n========== MARKET API FIELD NAMES ==========")

for item in api_fields.values():

    print(
        json.dumps(
            item,
            ensure_ascii=False
        )
    )

print("\n========== WEBSOCKET SOURCES ==========")

for source, count in socket_frames.items():

    print(
        "SOURCE:",
        source,
        "| FRAMES:",
        count
    )

print("\n========== WEBSOCKET FIELD NAMES ==========")

for item in socket_fields.values():

    print(
        json.dumps(
            item,
            ensure_ascii=False
        )
    )

result = {
    "run_id": RUN_ID,
    "generated_at": datetime.now(
        timezone.utc
    ).isoformat(),
    "dom": dom_results,
    "second_dom": second,
    "api_requests": dict(requests),
    "api_fields": list(api_fields.values()),
    "websocket_sources": sorted(
        set(socket_sources.values())
    ),
    "websocket_frames": dict(socket_frames),
    "websocket_fields": list(
        socket_fields.values()
    ),
    "errors": dict(errors)
}

destination = OUTPUT / "targeted-discovery.json"

destination.write_text(
    json.dumps(
        result,
        ensure_ascii=False,
        indent=2
    ),
    encoding="utf-8"
)

destination.chmod(0o600)

print("\n========== FINAL RESULT ==========")
print("DOM_LABELS:", len(dom_results))
print("API_SOURCES:", len(requests))
print("API_FIELDS:", len(api_fields))
print(
    "WEBSOCKET_SOURCES:",
    len(set(socket_sources.values()))
)
print("WEBSOCKET_FIELDS:", len(socket_fields))
print("ERRORS:", dict(errors))
print("REPORT:", destination)
print("PROFILE_COPY: NO")
print("RAW_WEBSOCKET_STORAGE: NO")
print("TRADING_ACTIONS: NONE")
print("DATABASE_CHANGES: NONE")
print("STATUS: DISCOVERY_COMPLETED")

