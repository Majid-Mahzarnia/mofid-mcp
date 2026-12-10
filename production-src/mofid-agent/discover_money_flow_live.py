import os
import re
import json
import time
import tempfile
import shutil
import fcntl
import ast

from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit
from collections import Counter

from playwright.sync_api import sync_playwright

os.umask(0o077)

HOME = Path.home()

BASE = "https://tg.mofidonline.com"

COMMON = HOME / "snap/chromium/common"

MARKET = HOME / "market"

RUN_ID = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S"
)

OUTPUT = MARKET / "money-flow" / RUN_ID

OUTPUT.mkdir(
    parents=True,
    mode=0o700,
    exist_ok=True
)

ALLOWED_HOSTS = {
    "tg.mofidonline.com",
    "mofidonline.com"
}

FIELD_PATTERN = re.compile(
    r"client.?type|client.?stat|"
    r"money.?flow|cash.?flow|"
    r"individual|institutional|"
    r"retail|natural.?person|legal.?person|"
    r"real.?buy|real.?sell|"
    r"legal.?buy|legal.?sell|"
    r"buy.?count|sell.?count|"
    r"buy.?volume|sell.?volume|"
    r"buy.?value|sell.?value|"
    r"buy.?number|sell.?number|"
    r"trade.?volume|trade.?quantity|"
    r"haghighi|hoghoghi|"
    r"حقیقی|حقوقی|ورود پول|خروج پول",
    re.I
)

SENSITIVE = re.compile(
    r"token|password|credential|"
    r"authorization|cookie|"
    r"account|customer|national|"
    r"portfolio|balance|otp|"
    r"email|phone|mobile|session",
    re.I
)

requests = Counter()
responses = {}
fields = {}
sockets = {}
errors = Counter()

MAX_RESPONSES = 200
MAX_BODY_BYTES = 5 * 1024 * 1024
MAX_SOCKET_FRAMES = 150


def trusted(url):

    try:

        location = urlsplit(url)

        return (
            location.scheme in ("https", "wss")
            and location.hostname in ALLOWED_HOSTS
            and location.port in (None, 443)
        )

    except ValueError:
        return False


def safe_path(url):

    location = urlsplit(url)

    return location.hostname + location.path


def inspect(value, source, path="", depth=0):

    if depth > 12:
        return

    if isinstance(value, dict):

        for key, child in value.items():

            key = str(key)

            if SENSITIVE.search(key):
                continue

            location = (
                path + "." + key
                if path else key
            )

            if FIELD_PATTERN.search(key):

                identity = (
                    source,
                    location,
                    type(child).__name__
                )

                fields[identity] = {
                    "source": source,
                    "field": key,
                    "path": location,
                    "type": type(child).__name__
                }

            if isinstance(child, (dict, list)):

                inspect(
                    child,
                    source,
                    location,
                    depth + 1
                )

    elif isinstance(value, list):

        for item in value[:30]:

            inspect(
                item,
                source,
                path + "[]",
                depth + 1
            )


def capture_request(request):

    if not trusted(request.url):
        return

    location = urlsplit(request.url)

    if request.resource_type not in (
        "xhr",
        "fetch"
    ):
        return

    if SENSITIVE.search(location.path):
        return

    if not location.path.startswith(
        "/apigateway/api/"
    ):
        return

    key = request.method + " " + safe_path(
        request.url
    )

    requests[key] += 1


def capture_response(response):

    if len(responses) >= MAX_RESPONSES:
        return

    if not trusted(response.url):
        return

    location = urlsplit(response.url)

    if SENSITIVE.search(location.path):
        return

    if not location.path.startswith(
        "/apigateway/api/"
    ):
        return

    if response.request.resource_type not in (
        "xhr",
        "fetch"
    ):
        return

    if response.status != 200:
        return

    source = safe_path(response.url)

    if source in responses:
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

        if size and int(size) > MAX_BODY_BYTES:
            return

        body = response.body()

        if len(body) > MAX_BODY_BYTES:
            return

        data = json.loads(body)

        before = len(fields)

        inspect(data, source)

        responses[source] = {
            "status": response.status,
            "size": len(body),
            "root_type": type(data).__name__,
            "root_keys": [
                key for key in data
                if not SENSITIVE.search(str(key))
            ][:100] if isinstance(data, dict) else [],
            "matching_fields": len(fields) - before
        }

    except Exception as exc:

        errors[type(exc).__name__] += 1


def capture_socket(socket):

    if not trusted(socket.url):
        return

    source = safe_path(socket.url)

    if SENSITIVE.search(source):
        return

    sockets.setdefault(
        source,
        {
            "frames": 0,
            "parsed_json": 0
        }
    )

    def frame_received(payload):

        info = sockets[source]

        if info["frames"] >= MAX_SOCKET_FRAMES:
            return

        info["frames"] += 1

        if isinstance(payload, bytes):

            try:
                payload = payload.decode("utf-8")
            except UnicodeDecodeError:
                return

        if len(payload) > MAX_BODY_BYTES:
            return

        for part in payload.split("\x1e"):

            if not part.strip():
                continue

            try:

                data = json.loads(part)

                info["parsed_json"] += 1

                inspect(
                    data,
                    "WEBSOCKET:" + source
                )

            except ValueError:
                continue

    socket.on(
        "framereceived",
        frame_received
    )


# PROFILE_COPY_V2



print("========== START LOCKED MARKET BROWSER ==========")

print("RUN_ID:", RUN_ID)

# DIRECT_PROFILE_V3

from contextlib import contextmanager

@contextmanager
def locked_market_profile():

    profile = (
        Path.home()
        / "snap/chromium/common/mofid-auth"
    )

    if not profile.is_dir():
        raise RuntimeError("MARKET_PROFILE_MISSING")

    lock_path = Path.home() / "refresh/worker.lock"

    with lock_path.open("a") as lock:

        try:
            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError:
            raise RuntimeError("MARKET_BROWSER_BUSY")

        print("SHARED_BROWSER_LOCK: ACQUIRED")
        print("PROFILE_COPY: DISABLED")

        try:
            yield str(profile)

        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


with locked_market_profile() as profile:

    with sync_playwright() as p:

        context = p.chromium.launch_persistent_context(
            user_data_dir=profile,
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

            page = (
                context.pages[0]
                if context.pages
                else context.new_page()
            )

            page.on(
                "websocket",
                capture_socket
            )

            targets = [
                "/",
                "/market",
                "/trading-chart/IRT3AVNF0001",
                "/trading-chart/IRO1BMLT0001",
                "/trading-chart/IRO1FOLD0001"
            ]

            for target in targets:

                print(
                    "VISIT:",
                    target,
                    flush=True
                )

                try:

                    response = page.goto(
                        BASE + target,
                        wait_until="domcontentloaded",
                        timeout=60000
                    )

                    page.wait_for_timeout(10000)

                    if not trusted(page.url):

                        print("ORIGIN_CHANGED: STOP")
                        break

                    status = (
                        response.status
                        if response else None
                    )

                    print("HTTP:", status)

                    if status in (401, 403, 429):

                        print(
                            "ACCESS_RESTRICTED: STOP"
                        )

                        break

                    labels = page.get_by_text(
                        re.compile(
                            r"حقیقی|حقوقی|"
                            r"جریان پول|ورود پول|"
                            r"خروج پول|قدرت خریدار"
                        )
                    )

                    visible = set()

                    for label in labels.all()[:30]:

                        try:

                            if label.is_visible():

                                value = (
                                    label.inner_text(
                                        timeout=1000
                                    ).strip()
                                )

                                if 0 < len(value) <= 120:

                                    visible.add(value)

                        except Exception:
                            continue

                    for value in sorted(visible):

                        print(
                            "VISIBLE_MARKET_LABEL:",
                            value
                        )

                except Exception as exc:

                    errors[type(exc).__name__] += 1

                    print(
                        "PAGE_ERROR:",
                        type(exc).__name__
                    )

        finally:

            context.close()


print("\n========== DISCOVERED API REQUESTS ==========")

for endpoint, count in sorted(
    requests.items()
):

    print(count, endpoint)


print("\n========== JSON RESPONSE STRUCTURE ==========")

for source, info in sorted(
    responses.items()
):

    print(
        source,
        json.dumps(
            info,
            ensure_ascii=False
        )
    )


print("\n========== WEBSOCKET SOURCES ==========")

for source, info in sockets.items():

    print(
        source,
        json.dumps(info)
    )


print("\n========== MONEY FLOW FIELD CANDIDATES ==========")

for item in fields.values():

    print(
        "SOURCE:", item["source"],
        "| FIELD:", item["field"],
        "| TYPE:", item["type"],
        "| PATH:", item["path"]
    )


result = {
    "run_id": RUN_ID,
    "generated_at": datetime.now(
        timezone.utc
    ).isoformat(),
    "requests": dict(requests),
    "responses": responses,
    "websockets": sockets,
    "fields": list(fields.values()),
    "errors": dict(errors),
    "authenticated_profile_used": True
}

destination = OUTPUT / "discovery.json"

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
print("API_REQUEST_TYPES:", len(requests))
print("JSON_RESPONSE_TYPES:", len(responses))
print("WEBSOCKET_SOURCES:", len(sockets))
print("MATCHING_FIELDS:", len(fields))
print("ERRORS:", dict(errors))
print("REPORT:", destination)
print("AUTHENTICATED_PROFILE_USED: YES")
print("TRADING_ACTIONS: NONE")
print("DATABASE_CHANGES: NONE")
print("STATUS: DISCOVERY_COMPLETED")

