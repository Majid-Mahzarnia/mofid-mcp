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

        allowed_hosts = {
            "192.0.2.1",
            "192.0.2.1:443"
        }

        allowed_origins = {
            "https://192.0.2.1",
            "https://192.0.2.1:443"
        }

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

    server = ThreadingHTTPServer(
        ("0.0.0.0", 443),
        Handler
    )

    print("MOFID AUTH WEB READY", flush=True)


    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2

    tls.load_cert_chain(
        certfile="/etc/mofid-auth-web/ssl/server.crt",
        keyfile="/etc/mofid-auth-web/ssl/server.key"
    )

    server.socket = tls.wrap_socket(
        server.socket,
        server_side=True
    )

    server.serve_forever()
