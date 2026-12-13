"""The Basalt+ Agent service: `python -m harness` (port 8081). It serves the web app and its API:

  GET  /api/info                         models, defaults, the machine
  GET  /api/sessions                     the sessions;  POST: a new one {cwd | sandbox, mode, model, title}
  GET  /api/sessions/ID                  one session: its settings and whole log
  POST /api/sessions/ID/message          {text, images}: starts a turn, or joins the one under way
  POST /api/sessions/ID/stop | answer {ask_id, answer} | settings {mode, model, title, effort, archived} | compact
  DELETE /api/sessions/ID
  GET  /api/sessions/ID/stream?after=N   server-sent events: the log after event N, what is under way right now, then
                                         everything as it happens; a reload or a dropped phone reconnects with its last N
  GET  /api/stream                       server-sent events: the session list as it changes
  GET  /api/fs?path=                     folders, for the folder picker
  GET  /api/permissions; POST /api/permissions/remove {rule, project}

Anything not from this machine needs the key (~/.basalt/agent/key) as `Authorization: Bearer KEY`; the web app takes
it once from a pairing link (#key=...) and keeps it."""
from __future__ import annotations

import argparse
import ipaddress
import json
import mimetypes
import os
import queue
import re
import secrets
import socket
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from harness import permissions
from harness.agent import Manager
from harness.model import Model, ModelError
from harness.store import HOME, Store

WEB = Path(__file__).resolve().parent / "web"
BASALT_WEB = Path(__file__).resolve().parent.parent / "serve" / "web"
SHARED = {"/fonts/geist-latin-wght.woff2": "fonts/geist-latin-wght.woff2",
          "/fonts/geist-mono-latin-wght.woff2": "fonts/geist-mono-latin-wght.woff2",
          "/lib/mark.svg": "mark.svg", "/lib/marked.js": "marked.js"}
LOCAL = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
TAILNET = [ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48")]   # Tailscale's addresses


def tailnet(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return any(ip in n for n in TAILNET)


def agent_key() -> str:
    f = HOME / "key"
    if not f.is_file():
        HOME.mkdir(parents=True, exist_ok=True)
        f.write_text(secrets.token_urlsafe(24) + "\n")
        f.chmod(0o600)
    return f.read_text().strip()


def basalt_key() -> str:
    cfg = Path(os.environ.get("BASALT_CONFIG") or Path.home() / ".basalt" / "basalt_config.json")
    f = cfg.parent / "api_key"
    try:
        return f.read_text().strip()
    except OSError:
        return ""


def addresses(port: int) -> list[str]:
    """Where other devices reach this service: the Tailscale address first."""
    out = []
    try:
        import subprocess
        ip = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=3).stdout.split()
        out += [f"http://{x}:{port}" for x in ip]
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        host = socket.gethostname()
        for info in socket.getaddrinfo(host, None, socket.AF_INET):
            u = f"http://{info[4][0]}:{port}"
            if u not in out and not info[4][0].startswith("127."):
                out.append(u)
    except OSError:
        pass
    return out


class App:
    def __init__(self, basalt_url: str, port: int, require_key: bool = False):
        self.port = port
        self.require_key = require_key
        self.key = agent_key()
        self.model = Model(basalt_url, basalt_key())
        self.store = Store()
        self.manager = Manager(self.store, self.model)


class Handler(BaseHTTPRequestHandler):
    server_version = "BasaltAgent/1"
    protocol_version = "HTTP/1.1"
    app: App

    def log_message(self, fmt, *args):
        if os.environ.get("BASALT_AGENT_DEBUG"):
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    # ---- plumbing ----
    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj) -> bool:
        self._send(code, json.dumps(obj).encode(), "application/json")
        return True

    def _error(self, code: int, msg: str) -> bool:
        return self._json(code, {"error": msg})

    def _local(self) -> bool:
        return self.client_address[0] in LOCAL

    def _authorized(self) -> bool:
        """This machine always; by default also any device on the tailnet (Tailscale already vouches for it), and
        nothing else. With --require-key every other device needs the key, wherever it is."""
        if self._local():
            return True
        if not self.app.require_key:
            return tailnet(self.client_address[0])
        h = self.headers.get("Authorization", "")
        got = h[7:].strip() if h.startswith("Bearer ") else ""
        return bool(got) and secrets.compare_digest(got, self.app.key)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 40_000_000:
            raise ValueError("the request is too large")
        raw = self.rfile.read(n) if n else b"{}"
        if n and "json" not in (self.headers.get("Content-Type") or ""):
            raise ValueError("send JSON")
        data = json.loads(raw or b"{}")
        if not isinstance(data, dict):
            raise ValueError("send a JSON object")
        return data

    # ---- routes ----
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        path, q = u.path, dict(urllib.parse.parse_qsl(u.query))
        if not path.startswith("/api/"):
            return self._static(path)
        if not self._authorized():
            return self._error(401, "the key is needed")
        try:
            self._get(path, q)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            self._error(500, f"{type(e).__name__}: {e}")

    def do_POST(self):
        self._write("POST")

    def do_DELETE(self):
        self._write("DELETE")

    def _write(self, method):
        path = urllib.parse.urlsplit(self.path).path
        if not self._authorized():
            return self._error(401, "the key is needed")
        origin = self.headers.get("Origin")
        if origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
            return self._error(403, "another site may not do this")
        try:
            body = self._body() if method == "POST" else {}
            self._post(method, path, body)
        except (ValueError, KeyError, TypeError) as e:
            self._error(400, str(e))
        except Exception as e:
            self._error(500, f"{type(e).__name__}: {e}")

    def _static(self, path: str):
        if path in ("/", "/index.html") or re.fullmatch(r"/s/[\w-]+", path):
            f = WEB / "index.html"
        elif path in SHARED:                        # Basalt+'s own: the fonts, the mark, the markdown renderer
            f = BASALT_WEB / SHARED[path]
        else:
            f = (WEB / path.lstrip("/")).resolve()
            if WEB not in f.parents or not f.is_file():
                return self._error(404, "not found")
        if not f.is_file():
            return self._error(404, "not found")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if f.suffix == ".webmanifest":
            ctype = "application/manifest+json"
        self._send(200, f.read_bytes(), ctype + ("; charset=utf-8" if ctype.startswith(("text/", "application/j")) else ""))

    def _session(self, sid: str):
        a = self.app.manager.get(sid)
        if a is None:
            raise KeyError(f"no session {sid}")
        return a

    def _get(self, path: str, q: dict):
        app = self.app
        if path == "/api/info":
            try:
                models = app.model.models()
            except (ModelError, OSError) as e:
                models, err = [], str(e)
            else:
                err = None
            return self._json(200, {"models": models, "models_error": err, "home": str(Path.home()),
                                    "modes": list(permissions.MODES), "addresses": addresses(app.port),
                                    "local": self._local(), "key": app.key if self._local() and app.require_key else None,
                                    "key_required": app.require_key,
                                    "host": socket.gethostname()})
        if path == "/api/sessions":
            return self._json(200, {"sessions": app.store.list()})
        m = re.fullmatch(r"/api/sessions/([\w-]+)", path)
        if m:
            a = self._session(m.group(1))
            s = a.session
            return self._json(200, {"meta": s.meta, "events": s.events, "busy": a.busy})
        m = re.fullmatch(r"/api/sessions/([\w-]+)/stream", path)
        if m:
            a = self._session(m.group(1))
            return self._stream_session(a, int(q.get("after", -1)), float(q.get("since") or 0))
        if path == "/api/stream":
            return self._stream_list()
        if path == "/api/fs":
            return self._json(200, folders(q.get("path") or str(Path.home())))
        if path == "/api/permissions":
            return self._json(200, permissions._load())
        if path == "/api/skills":
            from harness.tools.agentic import skills
            found = skills(q.get("cwd") or str(Path.home()))
            return self._json(200, {"skills": [{"name": k, "description": v["description"], "path": str(v["path"])}
                                               for k, v in sorted(found.items())]})
        self._error(404, "no such API")

    def _post(self, method: str, path: str, body: dict):
        app = self.app
        if method == "POST" and path == "/api/sessions":
            sandbox = bool(body.get("sandbox"))
            cwd = body.get("cwd") or ""
            if not sandbox:
                cwd = str(Path(os.path.expanduser(cwd or str(Path.home()))).resolve())
                if not Path(cwd).is_dir():
                    raise ValueError(f"no folder {cwd}")
            mode = body.get("mode") or "default"
            if mode not in permissions.MODES:
                raise ValueError("mode: " + ", ".join(permissions.MODES))
            s = app.store.create(title=(body.get("title") or "").strip() or None, cwd=cwd if not sandbox else "",
                                 root=cwd if not sandbox else "", sandbox=sandbox, mode=mode,
                                 model=body.get("model") or None, effort=body.get("effort") or None)
            app.manager.attach(s)
            return self._json(200, {"session": s.summary()})
        if method == "POST" and path == "/api/permissions/remove":
            permissions.remove_rule(body["rule"], body.get("project"))
            return self._json(200, permissions._load())
        m = re.fullmatch(r"/api/sessions/([\w-]+)(?:/(\w+))?", path)
        if not m:
            return self._error(404, "no such API")
        sid, act = m.group(1), m.group(2)
        a = self._session(sid)
        if method == "DELETE" and not act:
            a.stop()
            a.procs.kill_all()
            app.store.delete(sid)
            app.manager.agents.pop(sid, None)
            return self._json(200, {"ok": True})
        if act == "message":
            text = str(body.get("text") or "")
            images = [im for im in body.get("images") or [] if isinstance(im, dict) and im.get("data")]
            images = [{"type": "base64", "media_type": im.get("media_type", "image/png"), "data": im["data"]} for im in images]
            if not text.strip() and not images:
                raise ValueError("an empty message")
            if not a.session.meta.get("title"):
                a.session.set(title=_title(text))
            queued = a.busy
            a.send(text, images)
            return self._json(200, {"ok": True, "queued": queued})
        if act == "stop":
            a.stop()
            return self._json(200, {"ok": True})
        if act == "answer":
            ok = a.answer(str(body["ask_id"]), body.get("answer") or {})
            return self._json(200 if ok else 404, {"ok": ok})
        if act == "settings":
            if "mode" in body:
                a.set_mode(body["mode"])
            upd = {k: body[k] for k in ("model", "title", "effort", "archived", "pinned") if k in body}
            if upd:
                a.session.set(**upd)
            return self._json(200, {"meta": a.session.meta})
        if act == "compact":
            if a.busy:
                raise ValueError("the agent is working; stop it first")
            threading.Thread(target=lambda: a.compact(a._model(), body.get("focus") or ""), daemon=True).start()
            return self._json(200, {"ok": True})
        self._error(404, "no such action")

    # ---- server-sent events ----
    def _sse_start(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def _sse(self, ev: dict):
        self.wfile.write(b"data: " + json.dumps(ev, separators=(",", ":")).encode() + b"\n\n")

    def _stream_session(self, a, after: int, since: float):
        s = a.session
        evs, changed, snap, q, now = s.watch(after, since)
        try:
            self._sse_start()
            self._sse({"kind": "hello", "meta": s.meta, "events": evs, "changed": changed, "live": snap, "busy": a.busy,
                       "reset": after >= len(s.events), "now": now})
            self.wfile.flush()
            self._pump(q)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            s.unwatch(q)

    def _stream_list(self):
        q: queue.Queue = queue.Queue(maxsize=5000)
        self.app.store.watchers.append(q)
        try:
            self._sse_start()
            self._sse({"kind": "hello", "sessions": self.app.store.list()})
            self.wfile.flush()
            self._pump(q)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            if q in self.app.store.watchers:
                self.app.store.watchers.remove(q)

    def _pump(self, q: queue.Queue):
        """Events as they come, batched a little (deltas arrive hundreds a second); a ping every 15 s keeps proxies and
        phones from dropping the connection."""
        last = time.time()
        while True:
            try:
                ev = q.get(timeout=15)
            except queue.Empty:
                self.wfile.write(b": ping\n\n")
                self.wfile.flush()
                continue
            batch = [ev]
            deadline = time.time() + 0.03
            while time.time() < deadline:
                try:
                    batch.append(q.get_nowait())
                except queue.Empty:
                    time.sleep(0.005)
            for e in batch:
                self._sse(e)
            self.wfile.flush()
            last = time.time()


def _title(text: str) -> str:
    t = re.sub(r"\s+", " ", text).strip()
    return (t[:60] + "…") if len(t) > 60 else (t or "New session")


def folders(path: str) -> dict:
    p = Path(os.path.expanduser(path)).resolve()
    if not p.is_dir():
        p = p.parent if p.parent.is_dir() else Path.home()
    try:
        dirs = sorted((d.name for d in p.iterdir() if d.is_dir() and not d.name.startswith(".")), key=str.lower)
    except OSError:
        dirs = []
    git = (p / ".git").exists()
    return {"path": str(p), "parent": str(p.parent) if p != p.parent else None, "dirs": dirs[:500], "git": git}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main(argv=None):
    ap = argparse.ArgumentParser(prog="basalt agent", description="The Basalt+ Agent service")
    ap.add_argument("--host", default=os.environ.get("BASALT_AGENT_HOST", "0.0.0.0"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("BASALT_AGENT_PORT", 8081)))
    ap.add_argument("--basalt", default=os.environ.get("BASALT_URL", "http://127.0.0.1:8080"),
                    help="the Basalt server the agent's models run on")
    ap.add_argument("--require-key", action="store_true", default=os.environ.get("BASALT_AGENT_REQUIRE_KEY") == "1",
                    help="other devices need the pairing key (~/.basalt/agent/key); by default this machine and the "
                         "devices on your tailnet get in without one, and nothing else does")
    a = ap.parse_args(argv)
    app = App(a.basalt, a.port, a.require_key)
    Handler.app = app
    srv = Server((a.host, a.port), Handler)
    print(f"Basalt+ Agent on http://{a.host}:{a.port} (models from {a.basalt})", flush=True)
    for u in addresses(a.port):
        print(f"  {u}/" + (f"#key={app.key}" if app.require_key else ""), flush=True)
    if not app.require_key:
        print("  open to this machine and your tailnet; --require-key asks other devices for a key", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.manager.shutdown()


if __name__ == "__main__":
    main()
