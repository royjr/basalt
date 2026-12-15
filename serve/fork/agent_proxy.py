"""Basalt+ fork: the agent under /agent on the Basalt server's own port. /agent itself is the Console's page, which shows
the agent as a view beside Models (fork.js); its code, files and API come from the agent service through here.

The agent is its own service (harness/, on 127.0.0.1:8081 by default) so a Basalt restart, which the Models page does
often, never stops a turn under way. The Basalt server passes /agent/... through to it, streams included.

Who may use it: the agent runs commands on this machine, so it is stricter than the model API. With a Basalt API key
every request needs that key (the Console's own lock); without one, only this machine and devices on the tailnet get in.
route(handler, path) returns False for any path outside /agent."""
from __future__ import annotations

import http.client
import ipaddress
import os
import re
import socket
import threading

AGENT = (os.environ.get("BASALT_AGENT_HOST", "127.0.0.1"), int(os.environ.get("BASALT_AGENT_PORT", 8081)))
LOCAL = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
TAILNET = [ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48")]
PASS = ("Content-Type", "Authorization", "Origin", "Accept", "Last-Event-ID", "Range", "If-Range", "Sec-Fetch-Site", "Accept-Encoding")   # Sec-Fetch-Site: the agent turns away other sites
DOWN = """<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Basalt+ Agent</title><body style="background:#090B0D;color:#E9ECEE;font:15px/1.6 system-ui,sans-serif;display:grid;
place-items:center;height:100vh;margin:0"><div style="max-width:440px;padding:24px"><h2 style="margin:0 0 8px">The agent is
not running</h2><p style="color:#A7B0B8">Start it on the Basalt+ machine with <code>basalt agent start</code> (or
<code>basalt agent enable</code> to start it with the machine), then reload this page.</p>
<p><a href="/" style="color:#FF7A3D">Back to the Console</a></p></div>"""


def _tailnet(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return any(ip in n for n in TAILNET)


def _has_key(h) -> bool:
    router = getattr(h.server, "router", None)
    return bool(router is not None and router.shared.api_key)


def _client(h) -> str:
    """The device asking. A proxy on this machine (Tailscale Serve, nginx) makes every request look local: it is who that
    proxy passes on. Serve names the tailnet device; Funnel (the public internet) is marked as such, or names a public
    address. "" for Funnel."""
    ip = h.client_address[0]
    if ip in LOCAL:
        if h.headers.get("Tailscale-Funnel-Request"):
            return ""
        if fwd := (h.headers.get("X-Forwarded-For") or "").split(",")[0].strip():
            return fwd
    return ip


def _allowed(h) -> bool:
    if _has_key(h):
        return h._authorized()             # answers 401 itself
    ip = _client(h)
    if ip and (ip in LOCAL or _tailnet(ip)):
        return True
    h._json(403, {"error": {"message": "the agent is open to this machine and your tailnet only (or start Basalt "
                                       "with an API key to open it to devices that have the key)"}})
    return False


SESSION = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")   # a session's id (older, or a UUID): /agent/ID is its page


def route(h, path: str) -> bool:
    if path != "/agent" and not path.startswith("/agent/"):
        return False
    if h.command == "GET" and path.startswith("/agent/web/"):
        # the Console's files, asked for from a chat's address without the page's <base href="/"> (an older copy of the
        # page, kept by a phone): web/mark.svg there is /agent/web/mark.svg, which is /web/mark.svg
        h.send_response(308)
        h.send_header("Location", h.path[len("/agent"):])
        h.send_header("Content-Length", "0")
        h.end_headers()
        return True
    if h.command == "GET" and "text/html" in (h.headers.get("Accept") or ""):
        m = re.fullmatch(r"/agent/s/([\w-]+)", path)              # the address an older version of the app used
        if m:
            h.send_response(308)
            h.send_header("Location", f"/agent/{m.group(1)}")
            h.send_header("Content-Length", "0")
            h.end_headers()
            return True
        raw, _, query = h.path.partition("?")
        if path == "/agent" and raw != "/agent":                  # /agent/: the page's relative links need /agent
            h.send_response(308)
            h.send_header("Location", "/agent" + (f"?{query}" if query else ""))
            h.send_header("Content-Length", "0")
            h.end_headers()
            return True
        if path == "/agent" or SESSION.fullmatch(path[len("/agent/"):]):   # a view of the Console's page, as /models is
            from serve.fork.models_page import PAGE
            body = PAGE.read_bytes()
            # relative links from / on every agent page: the app moves between /agent and /agent/ID without reloading
            body = body.replace(b"<head>", b'<head><base href="/">', 1)
            # a tapped field never zooms the page on a phone (iOS still lets you pinch to zoom)
            body = body.replace(b"initial-scale=1, viewport-fit=cover", b"initial-scale=1, maximum-scale=1, viewport-fit=cover", 1)
            # installable on a phone's home screen (where iOS allows push notifications): the agent's own manifest
            body = body.replace(b"</head>", b'<link rel="manifest" href="/agent/app.webmanifest">'
                                b'<meta name="mobile-web-app-capable" content="yes">'          # the standard name; iOS
                                b'<meta name="apple-mobile-web-app-capable" content="yes">'    # still reads the old one
                                b'<meta name="apple-mobile-web-app-title" content="Agent"></head>', 1)
            h.send_response(200)
            h.send_header("Content-Type", "text/html; charset=utf-8")
            h.send_header("Cache-Control", "no-cache")
            h.send_header("Content-Length", str(len(body)))
            h.end_headers()
            h.wfile.write(body)
            return True
    target = h.path[len("/agent"):] or "/"
    if target.startswith("//") or "//" in target.split("?")[0]:   # "/agent///api/…": the agent reads that as /api/…, which
        h._json(400, {"error": {"message": "bad path"}})          # the check below, on the raw text, wouldn't have seen
        return True
    api = target.startswith("/api/")
    if api and not _allowed(h):
        return True
    if api and (h.headers.get("Upgrade") or "").lower() == "websocket":
        return _socket(h, target)
    body = None
    if h.command == "POST":
        if "chunked" in (h.headers.get("Transfer-Encoding") or "").lower():
            h._json(411, {"error": {"message": "send a Content-Length"}})
            return True
        try:
            n = int(h.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0:
            h._json(400, {"error": {"message": "bad Content-Length"}})
            return True
        if n > 40_000_000:
            h._json(413, {"error": {"message": "too large"}})
            return True
        body = h.rfile.read(n) if n else b""
    headers = {k: h.headers[k] for k in PASS if h.headers.get(k)}
    headers["Host"] = h.headers.get("Host", "")             # the agent compares Origin with the Host the browser used
    headers["X-Forwarded-For"] = _client(h) or h.client_address[0]   # the device, for the agent to know where the user is
    try:
        conn = http.client.HTTPConnection(*AGENT, timeout=None if target.endswith("/stream") or "/stream?" in target else 120)
        conn.request(h.command, target, body=body, headers=headers)
        r = conn.getresponse()
    except OSError:
        if api:
            h._json(502, {"error": "the agent service is not running (basalt agent start)"})
        else:
            page = DOWN.encode()
            h.send_response(502)
            h.send_header("Content-Type", "text/html; charset=utf-8")
            h.send_header("Content-Length", str(len(page)))
            h.end_headers()
            h.wfile.write(page)
        return True
    try:
        h.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ("connection", "transfer-encoding", "server", "date", "keep-alive"):
                h.send_header(k, v)
        h.end_headers()
        if h.command == "HEAD":
            return True
        while True:                        # as it comes: a stream sends small pieces for as long as the page watches
            chunk = r.read1(65536)
            if not chunk:
                break
            h.wfile.write(chunk)
            h.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass                               # the page went away; closing our side ends the agent's stream too
    finally:
        conn.close()
    return True


def _socket(h, target: str) -> bool:
    """A WebSocket (live voice's line, harness/voice_ws.py): the upgrade goes on to the agent as it came, and from then
    on the bytes go both ways untouched until either side closes. The agent checks the Origin against the Host."""
    try:
        up = socket.create_connection(AGENT, timeout=10)
    except OSError:
        h._json(502, {"error": "the agent service is not running (basalt agent start)"})
        return True
    up.settimeout(None)
    lines = [f"GET {target} HTTP/1.1", f"Host: {h.headers.get('Host', '')}", "Upgrade: websocket", "Connection: Upgrade",
             f"X-Forwarded-For: {_client(h) or h.client_address[0]}"]
    for k in ("Origin", "Sec-WebSocket-Key", "Sec-WebSocket-Version", "Sec-WebSocket-Protocol"):   # no extensions: none spoken
        if h.headers.get(k):
            lines.append(f"{k}: {h.headers[k]}")
    h.close_connection = True                  # this connection is the socket's now
    down = h.connection
    down.settimeout(None)                      # quiet for long stretches (muted, listening): it ends when either side closes

    def pump(src_read, dst):
        try:
            while True:
                b = src_read(65536)
                if not b:
                    break
                dst.sendall(b)
        except OSError:
            pass
        finally:
            for s_ in (up, down):
                try:
                    s_.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    try:
        up.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        t = threading.Thread(target=pump, args=(up.recv, down), daemon=True)
        t.start()
        pump(h.rfile.read1, up)                # from the request's reader: it may hold the first frames already
        t.join(5)
    finally:
        up.close()
    return True
