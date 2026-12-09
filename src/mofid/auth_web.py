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
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; "
            "style-src 'unsafe-inline'; "
            "frame-ancestors 'none'; "
            "form-action 'none'"
        )
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):

        if self.path == "/healthz":
            self.send_content(
                200, "OK",
                "text/plain; charset=utf-8"
            )

        elif self.path == "/":
            self.send_content(
                200, HTML,
                "text/html; charset=utf-8"
            )

        else:
            self.send_content(
                404, "Not Found",
                "text/plain; charset=utf-8"
            )

    def do_POST(self):

        self.send_content(
            405, "Authentication not enabled",
            "text/plain; charset=utf-8"
        )
        self.close_connection = True


if __name__ == "__main__":

    server = ThreadingHTTPServer(
        ("127.0.0.1", 8090),
        Handler
    )

    print("MOFID AUTH WEB READY", flush=True)

    server.serve_forever()
