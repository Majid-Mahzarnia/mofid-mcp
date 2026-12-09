import os
import json
import time
import uuid
import fcntl

from pathlib import Path
from datetime import datetime, timezone

os.umask(0o077)

HOME = Path.home()
AUTH_DIR = HOME / "auth"
STATE_FILE = AUTH_DIR / "state.json"
WORKER_LOCK = HOME / "refresh/worker.lock"

PROFILE = HOME / "snap/chromium/common/mofid-auth"

AUTH_TIMEOUT = 180
REQUEST_COOLDOWN = 120

def now():
    return datetime.now(timezone.utc).isoformat()

def read_state():
    if not STATE_FILE.is_file():
        return {
            "status": "IDLE",
            "authenticated": None
        }

    with STATE_FILE.open(encoding="utf-8") as stream:
        return json.load(stream)

def write_state(**fields):
    AUTH_DIR.mkdir(mode=0o700, exist_ok=True)

    temporary = AUTH_DIR / (
        uuid.uuid4().hex + ".tmp"
    )

    allowed = {
        "status",
        "authenticated",
        "challenge_id",
        "started_at",
        "expires_at",
        "completed_at",
        "error"
    }

    state = {
        key: value
        for key, value in fields.items()
        if key in allowed
    }

    state["updated_at"] = now()

    try:
        temporary.write_text(
            json.dumps(state, ensure_ascii=False),
            encoding="utf-8"
        )

        temporary.chmod(0o600)
        temporary.replace(STATE_FILE)

    finally:
        temporary.unlink(missing_ok=True)

    return state

def credential_ready():
    directory = os.environ.get(
        "CREDENTIALS_DIRECTORY"
    )

    if not directory:
        return False

    root = Path(directory)

    return all(
        (root / name).is_file()
        and os.access(root / name, os.R_OK)
        for name in (
            "mofid-username",
            "mofid-password"
        )
    )

def get_auth_status():
    state = read_state()

    return {
        "status": state.get("status", "IDLE"),
        "authenticated": state.get("authenticated"),
        "credential_ready": credential_ready(),
        "profile_exists": PROFILE.is_dir(),
        "challenge_id": state.get("challenge_id"),
        "expires_at": state.get("expires_at"),
        "updated_at": state.get("updated_at"),
        "time": now()
    }

def profile_busy():
    with WORKER_LOCK.open("a") as lock:
        try:
            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError:
            return True

        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)

    return False


def verify_live_session():

    from urllib.parse import urlsplit
    from playwright.sync_api import sync_playwright

    with WORKER_LOCK.open("a") as lock:

        try:
            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError:
            return {
                "status": "BUSY",
                "authenticated": None
            }

        try:

            with sync_playwright() as p:

                context = p.chromium.launch_persistent_context(
                    user_data_dir=str(PROFILE),
                    executable_path="/snap/bin/chromium",
                    headless=True,
                    chromium_sandbox=True,
                    ignore_https_errors=False,
                    accept_downloads=False,
                    timeout=30000
                )

                try:

                    page = (
                        context.pages[0]
                        if context.pages
                        else context.new_page()
                    )

                    response = page.goto(
                        "https://tg.mofidonline.com/portfolio",
                        wait_until="domcontentloaded",
                        timeout=30000
                    )

                    page.wait_for_timeout(3000)

                    origin = urlsplit(page.url)

                    if (
                        origin.scheme == "https"
                        and origin.hostname == "login.emofid.com"
                        and origin.port in (None, 443)
                    ):

                        return write_state(
                            status="AUTH_REQUIRED",
                            authenticated=False
                        )

                    if (
                        origin.scheme == "https"
                        and origin.hostname == "tg.mofidonline.com"
                        and origin.port in (None, 443)
                        and response
                        and response.ok
                    ):

                        try:
                            page.get_by_role(
                                "button",
                                name="خروجی اکسل",
                                exact=True
                            ).wait_for(
                                state="visible",
                                timeout=10000
                            )

                        except Exception:

                            return write_state(
                                status="SESSION_UNVERIFIED",
                                authenticated=None
                            )

                        return write_state(
                            status="AUTHENTICATED",
                            authenticated=True
                        )

                    return write_state(
                        status="SESSION_UNVERIFIED",
                        authenticated=None
                    )

                finally:
                    context.close()

        except Exception as exc:

            return write_state(
                status="ERROR",
                authenticated=None,
                error=type(exc).__name__
            )

        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def load_credentials():

    directory = os.environ.get(
        "CREDENTIALS_DIRECTORY"
    )

    if not directory:
        raise RuntimeError(
            "CREDENTIALS_UNAVAILABLE"
        )

    root = Path(directory)

    username = (
        root / "mofid-username"
    ).read_text(encoding="utf-8")

    password = (
        root / "mofid-password"
    ).read_text(encoding="utf-8")

    if not username or not password:
        raise RuntimeError(
            "EMPTY_CREDENTIALS"
        )

    return username, password


import threading
import queue
import secrets
import socketserver
import socket
import struct
import pwd

from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

AUTH_MUTEX = threading.Lock()
AUTH_THREAD = None
AUTH_QUEUE = None
AUTH_DEADLINE = 0
AUTH_LAST_REQUEST = 0

AUTH_RUNTIME = {
    "status": "IDLE"
}

def auth_result(public=True):

    with AUTH_MUTEX:

        result = dict(AUTH_RUNTIME)

        if public:
            result.pop("form_token", None)

        return result

def auth_update(status, **fields):

    with AUTH_MUTEX:

        AUTH_RUNTIME.clear()

        AUTH_RUNTIME.update({
            "status": status,
            "updated_at": now(),
            **fields
        })

def trusted_page(page, hostname):

    parsed = urlsplit(page.url)

    return (
        parsed.scheme == "https"
        and parsed.hostname == hostname
        and parsed.port in (None, 443)
    )

def captcha_present(page):

    return page.locator(
        'input[id*="captcha" i]:visible, '
        'iframe[src*="captcha" i]:visible'
    ).count() > 0

def auth_worker(refresh_callback):

    global AUTH_DEADLINE

    success = False

    try:

        with WORKER_LOCK.open("a") as lock:

            try:
                fcntl.flock(
                    lock,
                    fcntl.LOCK_EX | fcntl.LOCK_NB
                )

            except BlockingIOError:
                auth_update("BUSY")
                return

            with sync_playwright() as p:

                context = p.chromium.launch_persistent_context(
                    user_data_dir=str(PROFILE),
                    executable_path="/snap/bin/chromium",
                    headless=True,
                    chromium_sandbox=True,
                    ignore_https_errors=False,
                    accept_downloads=False,
                    timeout=30000
                )

                try:

                    page = (
                        context.pages[0]
                        if context.pages
                        else context.new_page()
                    )

                    page.goto(
                        "https://tg.mofidonline.com/portfolio",
                        wait_until="domcontentloaded",
                        timeout=30000
                    )

                    page.wait_for_timeout(3000)

                    if trusted_page(page, "login.emofid.com"):

                        if captcha_present(page):
                            auth_update("CAPTCHA_REQUIRED")
                            return

                        user = page.locator("#user-name:visible")
                        password = page.locator("#password:visible")

                        if user.count() == 1 and password.count() == 1:

                            username, secret = load_credentials()

                            user.fill(username)
                            password.fill(secret)

                            del username
                            del secret

                            page.get_by_role(
                                "button",
                                name="ورود",
                                exact=True
                            ).click(timeout=15000)

                            page.wait_for_timeout(5000)

                    if trusted_page(page, "login.emofid.com"):

                        if captcha_present(page):
                            auth_update("CAPTCHA_REQUIRED")
                            return

                        otp = page.locator(
                            'input[autocomplete="one-time-code"]:visible'
                        )

                        if otp.count() != 1:
                            auth_update("LOGIN_NOT_COMPLETED")
                            return

                        AUTH_DEADLINE = time.monotonic() + 180

                        auth_update(
                            "OTP_REQUIRED",
                            form_token=secrets.token_urlsafe(32),
                            expires_in=180
                        )

                        try:
                            code = AUTH_QUEUE.get(timeout=180)

                        except queue.Empty:
                            auth_update("EXPIRED")
                            return

                        if time.monotonic() > AUTH_DEADLINE:
                            auth_update("EXPIRED")
                            return

                        if not trusted_page(page, "login.emofid.com"):
                            auth_update("UNEXPECTED_ORIGIN")
                            return

                        if captcha_present(page):
                            auth_update("CAPTCHA_REQUIRED")
                            return

                        remember = page.locator("#RememberMe:visible")

                        if (
                            remember.count() == 1
                            and remember.is_enabled()
                        ):
                            remember.check(timeout=5000)

                        otp.fill(code)
                        del code

                        page.get_by_role(
                            "button",
                            name="ادامه",
                            exact=True
                        ).click(timeout=15000)

                        page.wait_for_timeout(5000)

                    if not trusted_page(page, "tg.mofidonline.com"):
                        auth_update("LOGIN_NOT_COMPLETED")
                        return

                    page.goto(
                        "https://tg.mofidonline.com/portfolio",
                        wait_until="domcontentloaded",
                        timeout=30000
                    )

                    if not trusted_page(page, "tg.mofidonline.com"):
                        auth_update("AUTH_REQUIRED")
                        return

                    page.get_by_role(
                        "button",
                        name="خروجی اکسل",
                        exact=True
                    ).wait_for(
                        state="visible",
                        timeout=15000
                    )

                    success = True

                finally:
                    context.close()

        if success:

            auth_update("AUTHENTICATED")

            write_state(
                status="AUTHENTICATED",
                authenticated=True,
                completed_at=now()
            )

            refresh = refresh_callback()

            auth_update(
                "AUTHENTICATED",
                refresh_status=refresh.get("status")
            )

    except Exception as exc:

        auth_update(
            "ERROR",
            error=type(exc).__name__
        )

def start_authentication(refresh_callback):

    global AUTH_THREAD
    global AUTH_QUEUE
    global AUTH_LAST_REQUEST

    with AUTH_MUTEX:

        if AUTH_THREAD and AUTH_THREAD.is_alive():
            return {
                "status": AUTH_RUNTIME.get("status"),
                "message": "Authentication already running"
            }

        if time.monotonic() - AUTH_LAST_REQUEST < 120:
            return {"status": "COOLDOWN"}

        if not credential_ready():
            return {"status": "CREDENTIALS_UNAVAILABLE"}

        AUTH_LAST_REQUEST = time.monotonic()
        AUTH_QUEUE = queue.Queue(maxsize=1)

        AUTH_RUNTIME.clear()
        AUTH_RUNTIME["status"] = "STARTING"

        AUTH_THREAD = threading.Thread(
            target=auth_worker,
            args=(refresh_callback,),
            daemon=True
        )

        AUTH_THREAD.start()

    return {"status": "STARTING"}

def receive_otp(token, code):

    if (
        not isinstance(code, str)
        or not code.isascii()
        or not code.isdigit()
        or not 4 <= len(code) <= 8
    ):
        return {"status": "INVALID_FORMAT"}

    with AUTH_MUTEX:

        if AUTH_RUNTIME.get("status") != "OTP_REQUIRED":
            return {"status": "NO_ACTIVE_CHALLENGE"}

        if time.monotonic() > AUTH_DEADLINE:
            return {"status": "EXPIRED"}

        expected = AUTH_RUNTIME.get("form_token", "")

        if not isinstance(token, str):
            return {"status": "INVALID_CHALLENGE"}

        if not secrets.compare_digest(expected, token):
            return {"status": "INVALID_CHALLENGE"}

        AUTH_QUEUE.put_nowait(code)

        AUTH_RUNTIME.clear()
        AUTH_RUNTIME["status"] = "VERIFYING"

    return {"status": "ACCEPTED"}

class AuthIPCHandler(socketserver.StreamRequestHandler):

    def handle(self):

        self.request.settimeout(5)

        try:

            raw = self.request.getsockopt(
                socket.SOL_SOCKET,
                socket.SO_PEERCRED,
                struct.calcsize("3i")
            )

            pid, uid, gid = struct.unpack("3i", raw)

            expected_uid = pwd.getpwnam(
                "mofid-auth-web"
            ).pw_uid

            if uid != expected_uid:
                return

            raw = self.rfile.readline(2048)
            request = json.loads(raw)

            action = request.get("action")

            if action == "status":

                result = auth_result(public=False)

            elif action == "submit":

                result = receive_otp(
                    request.get("token"),
                    request.get("otp")
                )

            else:
                result = {"status": "UNSUPPORTED"}

            self.wfile.write(
                json.dumps(result).encode() + b"\n"
            )

        except Exception:
            pass

def start_auth_ipc():

    path = "/run/mofid-auth/auth.sock"

    if os.path.exists(path):
        os.unlink(path)

    server = socketserver.UnixStreamServer(
        path,
        AuthIPCHandler
    )

    import grp

    os.chown(
        path,
        -1,
        grp.getgrnam("mofid-auth-ipc").gr_gid
    )

    os.chmod(path, 0o660)

    threading.Thread(
        target=server.serve_forever,
        daemon=True
    ).start()

    return server
