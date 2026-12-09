from audit_logger import audited
from mcp.server.fastmcp import FastMCP
from datetime import datetime, timezone

mcp = FastMCP(
    "Portfolio Monitor",
    host="127.0.0.1",
    port=8000,
    stateless_http=True,
    json_response=True
)

@mcp.tool()
@audited
def test_connection() -> dict:
    """Check connectivity to Portfolio Server."""
    return {
        "status": "OK",
        "server": "agent",
        "version": "1.0.0",
        "time": datetime.now(timezone.utc).isoformat()
    }

@mcp.tool()
@audited
def get_portfolio() -> dict:
    """Return demonstration portfolio data."""
    return {
        "mode": "TEST",
        "wallex": {
            "currency": "USDT",
            "investment": 1000,
            "current_value": 1030,
            "profit": 30,
            "profit_percent": 3
        },
        "mofid": {
            "currency": "IRR",
            "investment": 100000000,
            "current_value": 98000000,
            "profit": -2000000,
            "profit_percent": -2
        }
    }


import socket
import json

def browser_request(command):
    try:
        with socket.socket(
            socket.AF_UNIX,
            socket.SOCK_STREAM
        ) as client:

            client.settimeout(100)
            client.connect("/run/mofid-browser/browser.sock")
            client.sendall((command + "\n").encode())

            with client.makefile("rb") as stream:
                return json.loads(stream.readline(4 * 1024 * 1024))

    except Exception as exc:
        return {
            "status": "ERROR",
            "error_type": type(exc).__name__
        }

@mcp.tool()
@audited
def browser_status() -> dict:
    """Check connectivity to the isolated Mofid browser service."""
    return browser_request("status")

@mcp.tool()
@audited
def browser_open() -> dict:
    """Open the public EasyTrader page in an isolated test browser."""
    return browser_request("open")

@mcp.tool()
@audited
def get_login_status() -> dict:
    """Check whether Mofid authentication has been configured."""
    return browser_request("login_status")


import base64
from mcp.server.fastmcp.utilities.types import Image

@mcp.tool()
@audited
def browser_inspect() -> dict:
    """Inspect visible fields and text on the public Mofid login page."""
    return browser_request("inspect")

@mcp.tool()
@audited
def browser_screenshot() -> Image:
    """Capture a screenshot of the public Mofid page using a temporary profile."""
    result = browser_request("screenshot")

    if result.get("status") != "OK":
        raise RuntimeError(
            "Public screenshot failed: " +
            str(result.get("error_type", "Unknown"))
        )

    data = base64.b64decode(
        result["image"],
        validate=True
    )

    return Image(data=data, format="jpeg")

@mcp.tool()
@audited
def browser_session_status() -> dict:
    """Report public-test profile configuration. No real account session is used."""
    return browser_request("session_status")


@mcp.tool()
@audited
def get_mofid_report() -> dict:
    """Read the latest locally generated Mofid financial summary and portfolio in IRR. This is a cached report, not a live quote. No trading actions are available."""
    return browser_request("mofid_report")


@mcp.tool()
@audited
def refresh_mofid_report() -> dict:
    """Request a read-only refresh of Mofid portfolio and historical financial reports. Returns queue status without waiting for the browser operation to finish."""
    return browser_request("refresh_mofid")


@mcp.tool()
@audited
def get_mofid_refresh_status() -> dict:
    """Check the current Mofid refresh operation, last successful update, and authentication status."""
    return browser_request("refresh_status")


@mcp.tool()
@audited
def request_mofid_login() -> dict:
    """Start Mofid authentication when the user requests account
    information and the existing session has expired.
    Uses credentials stored on Agent. If OTP is required,
    direct the user to the protected authentication page.
    Never request OTP in chat.
    Authentication success automatically queues portfolio refresh.
    """
    result = browser_request("start_auth")
    result["authentication_url"] = "https://192.0.2.1/"
    return result

@mcp.tool()
@audited
def get_mofid_auth_status() -> dict:
    """Check authentication progress.
    If OTP_REQUIRED, ask the user to use the protected web page.
    If AUTHENTICATED, check refresh status and continue the
    original financial report request using the latest report.
    """
    result = browser_request("auth_status")

    if result.get("status") == "OTP_REQUIRED":
        result["authentication_url"] = "https://192.0.2.1/"

    return result


@mcp.tool()
@audited
def get_market_opportunities() -> dict:
    """Return research candidates for the Iran stock market.

    Includes ten eligible candidates per investment horizon,
    equities and funds, moderate risk profile, technical scores,
    fundamental scores where available, liquidity and risk scores.

    Check freshness and last trade date before using prices.
    Scores are not probabilities of future profit.
    No trading action is performed.
    """
    return browser_request("market_opportunities")


@mcp.tool()
@audited
def refresh_market_scan() -> dict:
    """Queue an updated read-only market analysis.
    Returns immediately without waiting for the scan.
    Use get_market_scan_status to check completion.
    """
    return browser_request("market_refresh")


@mcp.tool()
@audited
def get_market_scan_status() -> dict:
    """Return market scanner status, latest successful report,
    report age, pending request and processing stage.
    """
    return browser_request("market_status")


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
