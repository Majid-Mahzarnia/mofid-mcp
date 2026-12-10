import os
from urllib.parse import urlsplit
import socket
import json
import html
from urllib.parse import parse_qs
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HTML = """<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport"
      content="width=device-width, initial-scale=1">
<title>Mofid MCP</title>
<style>
* { box-sizing: border-box; }
body {
    margin: 0;
    background: #f1f5f9;
    color: #172033;
    font-family: Tahoma, Arial, sans-serif;
    min-height: 100vh;
    display: grid;
    place-items: center;
    padding: 20px;
}
.card {
    width: 100%;
    max-width: 420px;
    background: white;
    padding: 32px;
    border-radius: 18px;
    border: 1px solid #dce3eb;
    text-align: center;
}
h1 { font-size: 24px; }
p { font-size: 14px; line-height: 2; }
input {
    width: 100%;
    padding: 15px;
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    text-align: center;
    font-size: 26px;
    direction: ltr;
    letter-spacing: 8px;
}
button {
    width: 100%;
    padding: 14px;
    margin-top: 16px;
    background: #16794b;
    color: white;
    border: none;
    border-radius: 10px;
    font-size: 16px;
}
button:disabled {
    opacity: .5;
    cursor: not-allowed;
}
.note {
    margin-top: 20px;
    color: #64748b;
    font-size: 12px;
}
</style>
</head>
<body>
<main class="card">
<h1>Mofid MCP</h1>
<p>احراز هویت دو مرحله‌ای کارگزاری مفید</p>
<input
    type="text"
    inputmode="numeric"
    autocomplete="one-time-code"
    maxlength="8"
    placeholder="------"
    aria-label="OTP"
    disabled
>
<button disabled>تأیید و ورود</button>
<p class="note">
سامانه در مرحله آماده‌سازی است.
</p>
</main>
</body>
</html>
"""

def auth_origin_policy():
    """Return exact configured HTTPS Host and Origin allowlists.

    Missing or malformed configuration fails closed.
    Do not infer the trusted origin from request headers.
    """
    try:
        value = os.environ.get("PORTFOLIO_AUTH_URL", "").strip()
        if not value or any(ch.isspace() for ch in value):
            return set(), set()
        parsed = urlsplit(value)
        if (
            parsed.scheme.lower() != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
            or parsed.port not in (None, 443)
        ):
            return set(), set()
        name = parsed.hostname.lower()
        host = f"[{name}]" if ":" in name else name
        hosts = {host, f"{host}:443"}
        if parsed.netloc.lower() not in hosts:
            return set(), set()
        return hosts, {f"https://{item}" for item in hosts}
    except (ValueError, TypeError):
        return set(), set()


class Handler(BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        pass

    def send_content(self, status, content, content_type):

        data = content.encode("utf-8")

        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; "
            "style-src 'unsafe-inline'; "
            "frame-ancestors 'none'; "
            "form-action 'self'"
        )
        self.end_headers()
        self.wfile.write(data)


    def check_basic_auth(self):

        import base64
        import hashlib
        import hmac
        import json

        try:
            with open(
                "/etc/mofid-auth-web/basic-auth.json",
                encoding="utf-8"
            ) as stream:
                config = json.load(stream)

            header = self.headers.get(
                "Authorization", ""
            )

            if not header.startswith("Basic "):
                return False

            if len(header) > 4096:
                return False

            decoded = base64.b64decode(
                header[6:],
                validate=True
            ).decode("utf-8")

            username, password = decoded.split(":", 1)

            if not hmac.compare_digest(
                username.encode(),
                config["username"].encode()
            ):
                return False

            digest = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode(),
                bytes.fromhex(config["salt"]),
                config["iterations"]
            )

            return hmac.compare_digest(
                digest.hex(),
                config["digest"]
            )

        except Exception:
            return False

    def require_basic_auth(self):

        if self.check_basic_auth():
            return True

        self.send_response(401)

        self.send_header(
            "WWW-Authenticate",
            'Basic realm="Mofid MCP", charset="UTF-8"'
        )

        self.send_header(
            "Cache-Control", "no-store"
        )

        self.send_header(
            "Content-Length", "0"
        )

        self.send_header(
            "Connection", "close"
        )

        self.end_headers()

        self.close_connection = True

        return False



    def auth_ipc(self, payload):

        with socket.socket(socket.AF_UNIX) as client:

            client.settimeout(10)

            client.connect("/run/mofid-auth/auth.sock")

            client.sendall(
                json.dumps(payload).encode("utf-8")
                + bytes([10])
            )

            with client.makefile("rb") as stream:

                response = stream.readline(8192)

                if not response:
                    raise RuntimeError("Empty IPC response")

                return json.loads(response)


    def render_auth_page(self, message=""):

        state = self.auth_ipc({"action": "status"})

        status = state.get("status", "UNKNOWN")

        form = ""

        if status == "OTP_REQUIRED":

            token = html.escape(
                state["form_token"],
                quote=True
            )

            form = (
                '<form method="post" action="/">'
                '<input type="hidden" name="token" value="'
                + token +
                '">'
                '<input type="password" name="otp" '
                'inputmode="numeric" '
                'autocomplete="one-time-code" '
                'maxlength="8" required autofocus>'
                '<button type="submit">تأیید و ورود</button>'
                '</form>'
            )

        else:

            form = (
                '<p><a href="/">بررسی مجدد وضعیت</a></p>'
            )

        return (
            '<!DOCTYPE html>'
            '<html lang="fa" dir="rtl">'
            '<meta charset="utf-8">'
            '<meta name="viewport" '
            'content="width=device-width, initial-scale=1">'
            '<title>Mofid MCP</title>'
            '<style>'
            'body{font-family:Tahoma,Arial;'
            'background:#f1f5f9;'
            'display:grid;place-items:center;'
            'min-height:100vh;margin:0}'
            'main{background:white;padding:30px;'
            'width:85%;max-width:380px;'
            'border-radius:16px;text-align:center}'
            'input,button{box-sizing:border-box;'
            'width:100%;padding:14px;'
            'margin-top:12px;border-radius:8px;'
            'font-size:20px}'
            'input{text-align:center}'
            'button{background:#16794b;color:white;'
            'border:0}'
            '</style>'
            '<main><h1>Mofid MCP</h1>'
            '<p>احراز هویت دو مرحله‌ای</p>'
            '<p>' + html.escape(status) + '</p>'
            '<p>' + html.escape(message) + '</p>'
            + form +
            '</main></html>'
        )

    def do_GET(self):

        if not self.require_basic_auth():
            return

        if urlsplit(self.path).path == "/healthz":

            self.send_content(
                200, "OK",
                "text/plain; charset=utf-8"
            )

        elif urlsplit(self.path).path == "/":

            try:

                self.send_content(
                    200,
                    self.render_auth_page(),
                    "text/html; charset=utf-8"
                )

            except Exception:

                self.send_content(
                    503,
                    "Authentication engine unavailable",
                    "text/plain; charset=utf-8"
                )

        else:

            self.send_content(
                404, "Not Found",
                "text/plain; charset=utf-8"
            )

    def do_POST(self):

        if not self.require_basic_auth():
            return

        if urlsplit(self.path).path != "/":

            self.send_content(
                404, "Not Found",
                "text/plain; charset=utf-8"
            )
            return


        print(
            "ORIGIN_DIAGNOSTIC:",
            repr(self.headers.get("Origin")),
            "HOST:",
            repr(self.headers.get("Host")),
            "FETCH_SITE:",
            repr(self.headers.get("Sec-Fetch-Site")),
            flush=True
        )

        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "").lower()
        fetch_site = self.headers.get("Sec-Fetch-Site", "")

        allowed_hosts, allowed_origins = auth_origin_policy()

        if (
            host not in allowed_hosts
            or (
                origin not in allowed_origins
                and not (
                    origin in (None, "null")
                    and fetch_site == "same-origin"
                )
            )
            or fetch_site == "cross-site"
        ):

            self.send_content(
                403, "Invalid origin",
                "text/plain; charset=utf-8"
            )
            return

        try:

            length = int(
                self.headers.get("Content-Length", "0")
            )

            if not 0 < length <= 2048:
                raise ValueError()

            content = self.rfile.read(length)

            data = parse_qs(
                content.decode("utf-8"),
                strict_parsing=True,
                max_num_fields=4
            )

            result = self.auth_ipc({
                "action": "submit",
                "token": data["token"][0],
                "otp": data["otp"][0]
            })

            self.send_content(
                200,
                self.render_auth_page(
                    result.get("status", "")
                ),
                "text/html; charset=utf-8"
            )

        except Exception:

            self.send_content(
                400,
                "Invalid request",
                "text/plain; charset=utf-8"
            )


if __name__ == "__main__":

    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2

    tls.load_cert_chain(
        certfile="/etc/mofid-auth-web/ssl/server.crt",
        keyfile="/etc/mofid-auth-web/ssl/server.key"
    )

    # AUTH_WEB_BOUNDED_TLS_V101
    import threading

    class BoundedTLSServer(ThreadingHTTPServer):

        daemon_threads = True
        request_queue_size = 32

        def __init__(self, address, handler, context):

            self.tls_context = context
            self.slots = threading.BoundedSemaphore(16)

            super().__init__(address, handler)

        def process_request(self, request, address):

            if not self.slots.acquire(blocking=False):

                self.shutdown_request(request)
                return

            try:

                super().process_request(
                    request, address
                )

            except BaseException:

                self.slots.release()
                self.shutdown_request(request)
                raise

        def process_request_thread(self, request, address):

            secured = None

            try:

                request.settimeout(8)

                secured = self.tls_context.wrap_socket(
                    request,
                    server_side=True,
                    do_handshake_on_connect=False
                )

                secured.settimeout(8)
                secured.do_handshake()

                secured.settimeout(30)

                self.finish_request(
                    secured, address
                )

            except (TimeoutError, OSError, ssl.SSLError):

                pass

            except Exception:

                self.handle_error(
                    request, address
                )

            finally:

                try:

                    if secured is not None:

                        self.shutdown_request(secured)

                    else:

                        self.shutdown_request(request)

                finally:

                    self.slots.release()

    server = BoundedTLSServer(
        ("0.0.0.0", 443),
        Handler,
        tls
    )

    print(
        "MOFID AUTH WEB READY V10.1",
        flush=True
    )

    server.serve_forever()

