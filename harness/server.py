"""The Basalt+ Agent service: `python -m harness`, on 127.0.0.1:8081. The Basalt server serves it under /agent on its
own port (serve/fork/agent_proxy.py, which also decides who may use it); this service answers this machine only.
It serves the web app and its API:

  GET  /api/info                         models, defaults, the machine
  GET  /api/sessions                     the sessions;  POST: a new one {cwd | sandbox, mode, model, title}
  GET  /api/sessions/ID                  one session: its settings and whole log
  POST /api/sessions/ID/message          {text, images}: starts a turn, or joins the one under way
  POST /api/sessions/ID/stop | answer {ask_id, answer} | settings {mode, model, title, effort, style, archived} | compact
  POST /api/sessions/ID/delete
  GET  /api/sessions/ID/stream?after=N   server-sent events: the log after event N, what is under way right now, then
                                         everything as it happens; a reload or a dropped phone reconnects with its last N
  GET  /api/stream                       server-sent events: the session list as it changes
  GET  /api/fs?path=                     folders, for the folder picker
  GET  /api/search?q= (chats whose words hold every term)
  GET  /api/browser, POST /api/browser {use: fresh|chrome} (the Browser tool: a fresh one, or your Chrome)
  GET  /api/permissions; POST /api/permissions/remove {rule, project, kind} | add {rule, project, kind}"""
from __future__ import annotations

import argparse
import base64
import hmac
import gzip
import json
import mimetypes
import shutil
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
def basalt_key() -> str:
    cfg = Path(os.environ.get("BASALT_CONFIG") or Path.home() / ".basalt" / "basalt_config.json")
    f = cfg.parent / "api_key"
    try:
        return f.read_text().strip()
    except OSError:
        return ""


_ADDR: dict = {}


def addresses(port: int) -> list[str]:
    """addresses_now, asked at most once a minute: /api/info is polled, and each ask runs two tailscale commands."""
    hit = _ADDR.get(port)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    out = addresses_now(port)
    _ADDR[port] = (time.time(), out)
    return out


def addresses_now(port: int) -> list[str]:
    """Where the devices on the tailnet open the agent: first its tailnet name over HTTPS, when `tailscale serve` passes
    one to the Basalt server's port (a secure page, so phones can notify), then under /agent on the machine's address."""
    import subprocess
    out = []
    try:
        web = json.loads(subprocess.run(["tailscale", "serve", "status", "--json"], capture_output=True, text=True,
                                        timeout=3).stdout or "{}").get("Web") or {}
        for hostport, conf in web.items():
            proxy = ((conf.get("Handlers") or {}).get("/") or {}).get("Proxy") or ""
            if re.fullmatch(rf"https?://(127\.0\.0\.1|localhost):{port}/?", proxy):
                host, _, p = hostport.rpartition(":")
                out.append(f"https://{host}{'' if p == '443' else ':' + p}/agent")
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        pass
    try:
        ips = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=3).stdout.split()
    except (OSError, subprocess.SubprocessError):
        ips = []
    return out + [f"http://{x}:{port}/agent" for x in ips]


# a page shown walled off (_view) has no origin of its own, so its own links, pictures, styles and scripts come in marked
# "cross-site": they are let through, for these files only. Nothing here can be read by another page (no CORS), each
# page still runs sandboxed, and a session's id is random: another site can't name one to frame or load it
VIEW_RE = re.compile(r"^/api/sessions/[^/]+/view/")

class App:
    def __init__(self, basalt_url: str, port: int):
        self.port = port
        self.public_port = int(os.environ.get("BASALT_PORT", 8080))   # the Basalt server's, which serves /agent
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
        body = json.dumps(obj).encode()
        # a long chat's log runs to megabytes, a third of that gzipped: on a phone over the tailnet, seconds saved
        if len(body) > 32_768 and "gzip" in (self.headers.get("Accept-Encoding") or "") and self.command != "HEAD":
            self._send(code, gzip.compress(body, 5), "application/json", {"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
        else:
            self._send(code, body, "application/json")
        return True

    def _error(self, code: int, msg: str) -> bool:
        return self._json(code, {"error": msg})

    def _local(self) -> bool:
        return self.client_address[0] in LOCAL

    def _authorized(self) -> bool:
        return self._local() and self._host_ok()   # the Basalt server, passing /agent through, or a script on this machine

    def _host_ok(self) -> bool:
        """The address the request was sent to is one of this machine's own names: a numeric address, localhost, its own
        name, or its tailnet name. Another name means a page that made its own domain point here (DNS rebinding), to
        read the agent as if it were that page's own site."""
        import ipaddress
        import socket
        h = urllib.parse.urlsplit("//" + (self.headers.get("Host") or "")).hostname or ""
        h = h.strip("[]").lower().rstrip(".")
        if not h:
            return True                      # an HTTP/1.0 client with no Host: no name to have been tricked by
        try:
            ipaddress.ip_address(h)
            return True
        except ValueError:
            pass
        me = socket.gethostname().lower()
        extra = {x.strip().lower() for x in (os.environ.get("BASALT_AGENT_HOSTS") or "").split(",") if x.strip()}
        return (h == "localhost" or h.endswith(".localhost") or h.endswith(".ts.net") or h in extra
                or h in (me, me + ".local", me + ".lan", me + ".home"))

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
        if path.startswith("/api/ext/"):
            return self._ext(path, q, None)
        if not path.startswith("/api/"):
            return self._static(path)
        if not self._authorized():
            return self._error(403, "this service answers this machine only; open it at /agent on the Basalt server")
        # a read asked by another site's page (an <img>, an EventSource, a link): its browser says so, and it gets nothing
        # (the browser would hide most answers from that page anyway; the live browser's frame, an image, it wouldn't)
        if (self.headers.get("Sec-Fetch-Site") or "").lower() in ("cross-site", "same-site") and not VIEW_RE.match(path):
            return self._error(403, "another site may not do this")
        if path == "/api/voice/ws":            # live voice's socket (harness/voice_ws.py); from this page's own site only
            origin = self.headers.get("Origin") or ""
            if urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
                return self._error(403, "another site may not do this")
            from harness import voice_ws
            try:
                return voice_ws.serve(self)
            except (BrokenPipeError, ConnectionResetError):
                return
        try:
            self._get(path, q)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except NotFound as e:
            self._error(404, str(e))
        except Exception as e:
            self._error(500, f"{type(e).__name__}: {e}")

    def do_POST(self):
        self._write("POST")


    def _write(self, method):
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/api/ext/"):
            return self._ext(path, {}, self._body())
        if not self._authorized():
            return self._error(403, "this service answers this machine only; open it at /agent on the Basalt server")
        origin = self.headers.get("Origin")
        if origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
            return self._error(403, "another site may not do this")
        try:
            body = self._body() if method == "POST" else {}
            self._post(method, path, body)
        except NotFound as e:
            self._error(404, str(e))
        except (ValueError, KeyError, TypeError) as e:
            self._error(400, str(e))
        except Exception as e:
            self._error(500, f"{type(e).__name__}: {e}")

    def _ext(self, path: str, q: dict, body: dict | None):
        """The Chrome extension's line to the agent (browser.Ext): from this machine only, straight to this port (never
        through the Basalt server, which marks what it passes on with X-Forwarded-For and which other devices reach),
        and from an extension: it sends X-Basalt-Ext, a header a web page can only send after a CORS preflight this
        server never approves, and any Origin it sends is chrome-extension://, which no page can claim."""
        origin = self.headers.get("Origin") or ""
        from harness import browser
        sent = self.headers.get("X-Basalt-Ext") or ""
        if path == "/api/ext/pair" and body is not None:   # not paired: it asks, and the user allows it from any device
            ok = re.fullmatch(r"chrome-extension://([a-p]{32})", origin)    # Chrome sets this; no other extension can claim it
            key = str(body.get("key") or "")
            if (self.client_address[0] not in ("127.0.0.1", "::1") or self.headers.get("X-Forwarded-For") or not ok
                    or sent != "pair" or not re.fullmatch(r"[\w-]{32,100}", key)):
                return self._error(403, "only a Chrome extension, on this machine")
            if hmac.compare_digest(key.encode(), ext_key().encode()):
                return self._json(200, {"paired": True})
            no = DENIED.get(ok.group(1))
            if no and no[0] == key and time.time() - no[1] < 600:   # the user said no to this one: not asked again for a while
                return self._json(200, {"paired": False})
            fresh = not PAIRING or PAIRING.get("id") != ok.group(1) or time.time() - PAIRING.get("at", 0) > 600
            PAIRING.update(id=ok.group(1), key=key, at=time.time())
            if fresh:
                print(f"extension {ok.group(1)} asks to pair", flush=True)
                try:
                    from harness import push
                    push.notify("Basalt+ Agent", "A Chrome extension wants to connect to the agent. Open the agent to allow it.",
                                "/agent", tag="extpair")
                except Exception:
                    pass
            return self._json(200, {"paired": False})
        if sent == "1":                           # the extension from before pairing: it's told to reload (Settings > Browser)
            browser.Ext.stale = time.time()
        if (self.client_address[0] not in ("127.0.0.1", "::1") or self.headers.get("X-Forwarded-For")
                or not hmac.compare_digest(sent.encode(), ext_key().encode())
                or (origin and not origin.startswith("chrome-extension://"))):
            if sent not in ("", "1") and time.time() - getattr(browser.Ext, "said_bad", 0) > 60:
                browser.Ext.said_bad = time.time()
                print("extension refused: a key that isn't this agent's", flush=True)
            return self._error(403, "only the Basalt Agent extension, on this machine, paired by opening the agent's page")
        try:
            if path == "/api/ext/poll" and body is None:
                return self._json(200, {"jobs": browser.Ext.poll(str(q.get("v") or ""))})
            if path == "/api/ext/ping" and body is None:   # the popup's check: is the agent there (answers at once)
                browser.Ext.seen = time.time()
                return self._json(200, {"ok": True})
            if path == "/api/ext/result" and body is not None:
                browser.Ext.result(body["id"], body.get("result"), str(body.get("error") or ""))
                return self._json(200, {"ok": True})
        except (BrokenPipeError, ConnectionResetError):
            return
        except (ValueError, KeyError, TypeError) as e:
            return self._error(400, str(e))
        return self._error(404, "no such endpoint")

    def _static(self, path: str):
        if path in ("/", "/index.html") or re.fullmatch(r"/s/[\w-]+", path):   # the app is a view of Basalt's page
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.app.public_port}/agent")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path in SHARED:                        # Basalt+'s own: the fonts, the mark, the markdown renderer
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
        extra = {"Service-Worker-Allowed": "/agent"} if f.name == "sw.js" else None   # the worker serves /agent (the app's pages; the manifest's scope is
                                                                                        # wider, "/", so the Console's tabs stay in the app)
        self._send(200, f.read_bytes(), ctype + ("; charset=utf-8" if ctype.startswith(("text/", "application/j")) else ""), extra)

    def _session(self, sid: str):
        a = self.app.manager.get(sid)
        if a is None:
            raise NotFound(f"no session {sid}: it was deleted, or never existed")
        return a

    def _profile(self, body: dict | None = None):
        """The user's name, shared by every device (the user menu): GET it, or POST {name} (empty: forget it)."""
        f = HOME / "profile.json"
        try:
            prof = json.loads(f.read_text()) if f.is_file() else {}
        except (OSError, ValueError):
            prof = {}
        if body is not None:
            name = str(body.get("name") or "").strip()[:40]
            prof = {**prof, "name": name} if name else {k: v for k, v in prof.items() if k != "name"}
            tmp = f.with_suffix(".tmp"); tmp.write_text(json.dumps(prof)); tmp.replace(f)
        return self._json(200, {"name": prof.get("name") or ""})

    def _get(self, path: str, q: dict):
        if path == "/api/extkey":                # the extension's pairing: read by its script on this page (wake.js), and
            # by nothing else: only this page's own origin gets it (another site's page, another extension, a typed address no)
            if (self.headers.get("Sec-Fetch-Site") or "").lower() != "same-origin":
                print(f"extension key refused (Sec-Fetch-Site {self.headers.get('Sec-Fetch-Site')!r})", flush=True)
                return self._error(403, "only the agent's own page")
            print("extension key given to the agent's page", flush=True)
            return self._json(200, {"key": ext_key()})
        if path == "/api/extpair":               # an extension waiting to be allowed (the page shows it, on any device)
            live = PAIRING and time.time() - PAIRING["at"] < 120
            return self._json(200, {"pairing": {"id": PAIRING["id"]} if live else None})
        if path == "/api/profile":
            return self._profile()
        app = self.app
        if path == "/api/thinking":
            try:
                return self._json(200, app.model.thinking_levels())
            except (ModelError, OSError, ValueError) as e:
                return self._json(200, {"model": None, "levels": [], "auto": None, "alias": {}, "error": str(e)})
        if path == "/api/info":
            try:
                models = app.model.models()
            except (ModelError, OSError) as e:
                models, err = [], str(e)
            else:
                err = None
            return self._json(200, {"models": models, "models_error": err, "home": str(Path.home()),
                                    "modes": list(permissions.MODES), "addresses": addresses(app.public_port),
                                    "key_required": bool(basalt_key()),
                                    "host": socket.gethostname()})
        if path == "/api/sessions":
            return self._json(200, {"sessions": app.store.list()})
        m = re.fullmatch(r"/api/sessions/([\w-]+)", path)
        if m:
            a = self._session(m.group(1))
            s = a.session
            return self._json(200, {"meta": s.meta, "events": s.events, "busy": a.busy})
        m = re.fullmatch(r"/api/sessions/([\w-]+)/(file|files|files\.zip|context|agents)", path)
        if m:
            a = self._session(m.group(1))
            if m.group(2) == "agents":            # the subagents it started (hidden from the chat list): the Agents button
                kids = [app.store.get(k) for k, x in list(app.store.sessions.items()) if x.meta.get("parent") == a.session.id]
                return self._json(200, {"agents": sorted((k.summary() for k in kids if k), key=lambda x: x.get("created") or 0)})
            if m.group(2) == "context":
                return self._json(200, a.context_report())
            if m.group(2) == "files":
                return self._json(200, {"files": files_now(a)})
            if m.group(2) == "file":
                return self._file(a, q.get("path", ""), bool(q.get("download")))
            return self._zip(a)
        m = re.fullmatch(r"/api/sessions/([\w-]+)/browser", path)
        if m:
            from harness import browser_live
            self._session(m.group(1))
            return self._json(200, browser_live.status(app.store, m.group(1)))
        m = re.fullmatch(r"/api/sessions/([\w-]+)/browser/frame", path)
        if m:                                     # the agent's browser as it is now (harness/browser_live.py)
            from harness import browser_live
            self._session(m.group(1))
            img, extra = browser_live.frame(app.store, m.group(1), int(q.get("w") or 0), int(q.get("seen") or 0))
            if img:
                return self._send(200, img, "image/jpeg", extra)
            return self._json(404 if extra == "no browser open" else 503, {"error": extra})   # 503: open, no frame yet
        m = re.fullmatch(r"/api/sessions/([\w-]+)/view(/.+)", path)
        if m:                                     # a page in Files, at an address: its relative links find the files beside it
            return self._view(self._session(m.group(1)), urllib.parse.unquote(m.group(2)))
        m = re.fullmatch(r"/api/sessions/([\w-]+)/stream", path)
        if m:
            a = self._session(m.group(1))
            return self._stream_session(a, int(q.get("after", -1)), float(q.get("since") or 0))
        if path == "/api/stream":
            return self._stream_list()
        if path == "/api/procs":
            return self._json(200, {"procs": running_procs(app.manager)})
        if path == "/api/fs":
            from harness import access as acc
            got = folders(q.get("path") or str(Path.home()))
            return self._json(200, {**got, "problem": acc.folder_problem(got["path"]) if got.get("path") else ""})   # why it can't be a chat's folder
        if path == "/api/search":                 # ?q=: the chats whose words hold every term, for the sidebar's find
            return self._json(200, {"results": search_chats(app.store, q.get("q") or "")})
        if path == "/api/permissions":
            return self._json(200, permissions._load())
        if path == "/api/push":
            from harness import push
            try:
                key = push.public_key()
            except ImportError:
                key = None                         # no cryptography in this Python: push is off
            return self._json(200, {"key": key, "devices": push.devices()})
        if path == "/api/browser":                # the Browser tool's profile: a fresh one or a copy of one of yours
            from harness import browser
            return self._json(200, {**browser.settings(), "chrome": browser.chrome_state(),
                                    "ext_dir": str(Path(__file__).resolve().parent / "chrome-extension")})
        if path == "/api/artifacts":              # every file the agent made, in every chat (the Artifacts page)
            from harness import artifacts
            return self._json(200, {"artifacts": artifacts.listing(app.store)})
        if path == "/api/daydream":               # what the agent made in its free time (harness/daydream.py)
            from harness import daydream
            return self._json(200, daydream.api(app.daydream, every=bool(q.get("all"))))
        if path == "/api/usage":                          # lifetime totals (harness/usage.py)
            from harness import usage
            return self._json(200, usage.server_api() if q.get("server") else usage.api())
        if path == "/api/updates":                        # the fork on GitHub ahead of this copy? (harness/updates.py)
            from harness import updates
            return self._json(200, updates.state())
        if path == "/api/failures":                       # the failure log (harness/failures.py), newest first
            from harness import failures
            return self._json(200, {"failures": failures.listing(int(q.get("limit") or 200))})
        if path == "/api/routines":
            from harness import routines
            return self._json(200, {"routines": routines.listing()})
        if path == "/api/memory":
            from harness.tools import memory
            return self._json(200, memory.every())
        if path == "/api/skills":
            from harness.tools.agentic import skills
            found = skills(q.get("cwd") or str(Path.home()))
            return self._json(200, {"skills": [{"name": k, "description": v["description"], "path": str(v["path"])}
                                               for k, v in sorted(found.items())]})
        self._error(404, "no such API")

    def _post(self, method: str, path: str, body: dict):
        app = self.app
        if method == "POST" and path in ("/api/stt", "/api/stt/warm"):   # hearing (live voice, dictation): VAD + Whisper (harness/voice.py)
            from harness import voice
            if path == "/api/stt/warm":
                voice.warm_hearing()
                return self._json(200, {"available": voice.can_hear(), "ready": voice.hearing_ready(),
                                        "failed": voice._hstate["failed"]})
            try:
                return self._json(200, {"events": voice.hear(str(body.get("id") or ""), str(body.get("pcm") or ""),
                                                             bool(body.get("reset")), bool(body.get("flush")),
                                                             opts={"sens": str(body.get("sens") or "auto")[:4], "meter": bool(body.get("meter"))} if body.get("reset") else None)})
            except RuntimeError as e:
                return self._error(503, str(e))
        if method == "POST" and path in ("/api/tts", "/api/tts/warm"):   # speech: Kokoro (harness/voice.py) or Chatterbox
            from harness import cbox, voice                                # (harness/cbox.py), as Settings › Voice says
            expressive = body.get("engine") == "cbox" and cbox.available()
            if path == "/api/tts/warm":
                if expressive:
                    cbox.warm()
                voice.warm()                                               # Kokoro too: it speaks while Chatterbox loads
                return self._json(200, {"available": voice.available() or expressive, "voices": list(voice.VOICES),
                                        "expressive": cbox.ready(), "cvoices": cbox.voices()})
            try:
                wav = cbox.wav(str(body.get("text") or ""), str(body.get("lang") or "en"), float(body.get("ex") or 0.5),
                               str(body.get("voice") or ""), str(body.get("mood") or "")) \
                    if expressive and cbox.ready() else None
                if wav is None:                                            # not up yet (or it failed): Kokoro says it
                    if expressive:
                        cbox.warm()
                    from harness.cbox_voices import VOICES as MADE     # a Chatterbox voice: the Kokoro one it was made from
                    kv = str(body.get("voice") or "af_heart")
                    wav = voice.speak(str(body.get("text") or ""), MADE.get(kv, kv), float(body.get("speed") or 1.0))
            except RuntimeError as e:
                return self._error(503, str(e))
            return self._send(200, wav, "audio/wav")
        if method == "POST" and path == "/api/sessions":
            # {access: sandbox|read|folders|everything, folders: [...]}; older pages: {sandbox: true} or {cwd}
            from harness import access as acc
            step = body.get("access") or ("sandbox" if body.get("sandbox") else "folders")
            if step not in acc.STEPS:
                raise ValueError("access: " + ", ".join(acc.STEPS))
            folders = body.get("folders") or ([body["cwd"]] if body.get("cwd") else [])
            folders = list(dict.fromkeys(str(Path(os.path.expanduser(f)).resolve()) for f in folders if f))
            if step == "folders" and not folders:
                raise ValueError("Folders needs a folder")
            for f in folders:
                if not Path(f).is_dir():
                    raise ValueError(f"no folder {f}")
                if step == "folders" and (why := acc.folder_problem(f)):
                    raise ValueError(why)
            mode = permissions.normal(body.get("mode") or "auto")
            here = folders[0] if folders and step in ("folders", "everything") else ""
            s = app.store.create(title=(body.get("title") or "").strip() or None, cwd=here, root=here,
                                 sandbox=step == "sandbox", access=step, folders=folders, mode=mode,
                                 model=body.get("model") or None, effort=body.get("effort") or None,
                                 style=body.get("style") or None)
            if not here:                           # Read, or no folder: it starts in its scratch folder
                box = acc.scratch(s.meta, s.id)
                box.mkdir(parents=True, exist_ok=True)
                s.set(cwd=str(box))
            app.manager.attach(s)
            return self._json(200, {"session": s.summary()})
        if method == "POST" and path == "/api/procs/kill":     # {session, id}: one background process, from any page
            a = self._session(str(body.get("session") or ""))
            if body.get("kind") == "agent":                     # a background subagent: stopped like its chat's Stop
                a.stop()
                return self._json(200, {"ok": True, "text": "stopped", "procs": running_procs(app.manager)})
            res = a.procs.kill(str(body.get("id") or ""), by="you, from the Background list" + device_of(self.headers.get("User-Agent", "")))
            return self._json(200, {"ok": True, "text": res.content, "procs": running_procs(app.manager)})
        if method == "POST" and path in ("/api/push/subscribe", "/api/push/unsubscribe", "/api/push/test"):
            from harness import push
            if path.endswith("subscribe") and not path.endswith("unsubscribe"):
                push.subscribe(body.get("subscription") or {}, str(body.get("name") or ""))
            elif path.endswith("unsubscribe"):
                push.unsubscribe(str(body.get("id") or ""))
            else:
                n = push.notify("Basalt+ Agent", "Notifications work on this device.", "/agent", tag="test")
                return self._json(200, {"sent": n, "devices": push.devices()})
            return self._json(200, {"devices": push.devices()})
        if method == "POST" and path == "/api/daydream":
            from harness import daydream
            return self._json(200, daydream.api(app.daydream, body))
        if method == "POST" and path == "/api/clientlog":   # a page that waited long for a chat: how its tries went
            plain = lambda x, n: re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(x))[:n]   # no forged lines or terminal escapes
            lines = [plain(x, 200) for x in (body.get("lines") or [])[:30]]
            print(f"slow chat load ({plain(body.get('ua') or '', 80)}): " + " | ".join(lines), flush=True)
            return self._json(200, {"ok": True})
        if method == "POST" and path == "/api/profile":
            return self._profile(body)
        if method == "POST" and path == "/api/updates":     # Check now: fetch and wait for it
            from harness import updates
            return self._json(200, updates.state(check=True))
        if method == "POST" and path == "/api/failures/clear":
            from harness import failures
            failures.clear()
            return self._json(200, {"failures": []})
        if method == "POST" and path in ("/api/routines/save", "/api/routines/delete", "/api/routines/run"):
            from harness import routines
            if path.endswith("save"):
                routines.upsert({k: body[k] for k in ("id", "name", "prompt", "repeat", "time", "day", "date", "minutes",
                                                      "sandbox", "cwd", "mode", "enabled") if k in body})
            elif path.endswith("delete"):
                routines.remove(str(body.get("id") or ""))
            else:                                  # run now, as a new chat; its id comes back to open it
                r = next((x for x in routines.load() if x["id"] == body.get("id")), None)
                if not r:
                    raise ValueError("no such routine")
                return self._json(200, {"session": app.scheduler.start(r), "routines": routines.listing()})
            return self._json(200, {"routines": routines.listing()})
        if method == "POST" and path in ("/api/memory/save", "/api/memory/delete"):   # {project: folder or null, name, ...}
            from harness.tools import memory
            from harness.tools.base import ToolError
            try:
                if path.endswith("save"):
                    if body.get("was") and body["was"] != body.get("name"):   # renamed: the old file goes
                        memory.delete(body.get("project") or None, body["was"])
                    memory.save(body.get("project") or None, str(body.get("name") or ""), str(body.get("text") or ""),
                                str(body.get("description") or ""))
                else:
                    memory.delete(body.get("project") or None, str(body.get("name") or ""))
            except ToolError as e:
                raise ValueError(str(e)) from None
            return self._json(200, memory.every())
        if method == "POST" and path == "/api/permissions/remove":
            permissions.remove_rule(body["rule"], body.get("project"), body.get("kind") or "allow")
            return self._json(200, permissions._load())
        if method == "POST" and path == "/api/extpair":   # the user's answer
            if not PAIRING or str(body.get("id") or "") != PAIRING["id"]:
                raise ValueError("that request is gone: the extension asks again within a few seconds")
            if body.get("allow"):
                set_ext_key(PAIRING["key"])
                print(f"extension {PAIRING['id']} paired by the user", flush=True)
            else:
                DENIED[PAIRING["id"]] = (PAIRING["key"], time.time())
            PAIRING.clear()
            return self._json(200, {"ok": True})
        if method == "POST" and path == "/api/browser":
            from harness import browser
            try:
                browser.save_settings(str(body.get("use") or ""))
            except ValueError as e:
                return self._error(400, str(e))
            return self._json(200, {**browser.settings(), "chrome": browser.chrome_state(),
                                    "ext_dir": str(Path(__file__).resolve().parent / "chrome-extension")})
        if method == "POST" and path == "/api/permissions/add":
            try:
                permissions.add_rule(str(body.get("rule") or ""), body.get("project") or None, body.get("kind") or "allow")
            except ValueError as e:
                return self._error(400, str(e))
            return self._json(200, permissions._load())
        m = re.fullmatch(r"/api/sessions/([\w-]+)/browser", path)
        if m and method == "POST":                # the user takes over the agent's browser, or hands it back
            from harness import browser_live
            self._session(m.group(1))
            return self._json(200, browser_live.act(app.store, m.group(1), body))
        m = re.fullmatch(r"/api/sessions/([\w-]+)(?:/(\w+))?", path)
        if not m:
            return self._error(404, "no such API")
        sid, act = m.group(1), m.group(2)
        a = self._session(sid)
        if act == "delete":                       # a chat goes with the subagents it started, and its sandbox
            for k in [sid] + app.store.children(sid):
                b = app.manager.agents.get(k)
                if b:
                    b.stop()
                    b.procs.kill_all(by="the chat being deleted")
                from harness import browser
                browser.close(k)                  # its Browser tool's Chrome, if it opened one
                app.store.delete(k)
                app.manager.agents.pop(k, None)
            return self._json(200, {"ok": True})
        if act == "message":
            if a.session.meta.get("parent"):      # a subagent answers to the agent that started it, not the user
                return self._json(409, {"error": "This is a subagent's session: talk to it from the chat that started it."})
            text = str(body.get("text") or "")
            from harness import device         # where the user is now: at this machine, or on another device
            dev = device.describe(self.headers.get("X-Forwarded-For") or self.client_address[0], self.headers.get("User-Agent") or "")
            if dev != a.session.meta.get("device"):
                a.session.set(device=dev)
            if "voice" in body and bool(body["voice"]) != bool(a.session.meta.get("voice")):
                a.session.set(voice=bool(body["voice"]))   # replies read aloud on the page that sent it: say lines (prompts.VOICE)
            images = [im for im in body.get("images") or [] if isinstance(im, dict) and im.get("data")]
            images = [{"type": "base64", "media_type": im.get("media_type", "image/png"), "data": im["data"]} for im in images]
            files = save_uploads(a, body.get("files") or [])
            ext = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}
            files += [{**f, "image": True} for f in save_uploads(a, [     # pictures too, so a reply can show them again
                {"name": f"image-{time.strftime('%H%M%S')}-{i + 1}.{ext.get(im['media_type'], 'png')}", "type": im["media_type"],
                 "data": im["data"]} for i, im in enumerate(images)])]
            if not text.strip() and not images and not files:
                raise ValueError("an empty message")
            g = a.session.meta.get("goal")
            if g and g.get("status") == "waiting":   # the goal asked the user; their answer puts it back to work
                a.session.set(goal={**g, "status": "active"})
            if not a.session.meta.get("title"):
                a.session.set(title=_title(text))      # for now: the model names it in a moment
                if text.strip():
                    threading.Thread(target=name_session, args=(app.model, a.session, text), daemon=True).start()
            elif text.strip() and retitle_due(a.session):   # the 2nd and 3rd: a better title, if a "hi" began it
                said = [e.get("text") or "" for e in a.session.events if e["kind"] == "user" and not e.get("subagent")]
                threading.Thread(target=rename_session, args=(app.model, a.session, said + [text]), daemon=True).start()
            queued = a.busy
            a.send(text, images, files, live=bool(body.get("live")))
            return self._json(200, {"ok": True, "queued": queued})
        if act == "rewind":                       # edit or retry a message: the chat goes back to just before it
            seq = int(body.get("seq", -1))
            evs = a.session.events
            if a.busy:
                raise ValueError("the agent is working; stop it first")
            if a.session.meta.get("parent"):
                return self._json(409, {"error": "This is a subagent's session."})
            if not (0 <= seq < len(evs)) or evs[seq]["kind"] != "user":
                raise ValueError("seq: one of your messages")
            a.session.rewind(seq)
            a.asks.clear()
            return self._json(200, {"ok": True})
        if act == "branch":                       # a new chat from before one of your messages; this one stays as it is
            seq = int(body.get("seq", -1))
            src = a.session
            if src.meta.get("parent"):
                return self._json(409, {"error": "This is a subagent's session."})
            evs = list(src.events)
            if not (0 <= seq < len(evs)) or evs[seq]["kind"] != "user":
                raise ValueError("seq: one of your messages")
            keep = {k: src.meta[k] for k in ("cwd", "root", "sandbox", "mode", "model", "effort", "style", "compact_at") if k in src.meta}
            s2 = app.store.create(title=f"{src.meta.get('title') or 'Chat'} (branch)", branched_from=src.id, **keep)
            with s2.lock:                          # the history so far, as it was (seq is each event's place)
                s2.events = [dict(e) for e in evs[:seq]]
                with open(s2.dir / "log.jsonl", "w") as f:
                    for e in s2.events:
                        f.write(json.dumps(e) + "\n")
            if src.meta.get("sandbox"):            # and its files, so the branch starts where the chat was
                from harness.store import HOME
                old_box = HOME / "sandboxes" / src.id
                if old_box.is_dir():
                    shutil.copytree(old_box, HOME / "sandboxes" / s2.id, symlinks=True, dirs_exist_ok=True)
            app.manager.attach(s2)
            return self._json(200, {"session": s2.id, "text": evs[seq].get("text") or ""})
        if act == "steer":
            return self._json(200, {"ok": a.steer()})
        if act == "unqueue":
            m = a.unqueue(int(body.get("index", -1)))
            return self._json(200, {"ok": m is not None, "text": m["text"] if m else None, "images": m["images"] if m else []})
        if act == "stop":
            a.stop()
            return self._json(200, {"ok": True})
        if act == "answer":
            ok = a.answer(str(body["ask_id"]), body.get("answer") or {})
            return self._json(200 if ok else 404, {"ok": ok})
        if act == "viewing":                      # the page has this chat on screen (or not): no pushes for it meanwhile
            from harness import push
            push.viewing(a.session.id, bool(body.get("on")))
            return self._json(200, {"ok": True})
        if act == "seen":
            a.session.mark_seen(float(body.get("t") or 0))
            return self._json(200, {"ok": True})
        if act == "retitle":
            t = regen_title(app.model, a.session)
            return self._json(200, {"ok": bool(t), "title": t})
        if act == "settings":
            if "mode" in body:
                a.set_mode(body["mode"])
            if "access" in body or "folders" in body:      # what the chat can reach: from its next step on
                a.top.set_access(body.get("access") or a.access[0], body["folders"] if "folders" in body else None)
            upd = {k: body[k] for k in ("model", "title", "effort", "style", "archived", "pinned", "compact_at") if k in body}
            if upd.get("compact_at") not in (None, "off", "0.5", "0.6", "0.7", "0.9"):
                raise ValueError("compact_at: one of 0.5, 0.6, 0.7, 0.9 or off")
            if "style" in upd and (upd["style"] or "") != (a.session.meta.get("style") or "") \
                    and (a.session.meta.get("branched_from") or any(e["kind"] == "user" for e in a.session.events)):
                # set when a chat starts (a branch keeps its chat's): switched on mid-chat, the model keeps the length of its own earlier replies
                raise ValueError("the style is set when a chat starts: start a new chat to use another")
            if upd:
                a.session.set(**upd)
            return self._json(200, {"meta": a.session.meta})
        if act == "react":                        # {seq, emoji}: a reaction to a reply; emoji null takes it back
            emoji = body.get("emoji")
            if emoji is not None and (not isinstance(emoji, str) or not 0 < len(emoji) <= 8):
                raise ValueError("emoji: one emoji, or null")
            a.react(int(body.get("seq")), emoji)
            return self._json(200, {"ok": True})
        if act == "goal":                         # {text}: work until it's met (agent.goal_check); {stop: true} drops it
            if body.get("stop"):
                g = a.session.meta.get("goal")
                if g and g.get("status") == "active":
                    a.session.set(goal={**g, "status": "stopped"})
                return self._json(200, {"meta": a.session.meta})
            text = str(body.get("text") or "").strip()
            if not text:
                raise ValueError("a goal needs its text: /goal make the tests pass")
            busy = a.busy
            a.session.set(goal={"text": text, "status": "active", "round": 0, "t": time.time(),
                                "fresh": busy})
            if not a.session.meta.get("title"):
                a.session.set(title=_title(text))
            if busy:      # not queued as a message as well (it showed twice): the turn under way takes it up as it ends
                return self._json(200, {"meta": a.session.meta})
            a.send(f"Goal: {text}\n\nWork on this until it is fully done and checked. After each turn you'll be asked whether "
                   "it is met; keep going until it is.")
            return self._json(200, {"meta": a.session.meta})
        if act == "research":                     # {text}: researched with subagents into a cited report (harness/research.py)
            text = str(body.get("text") or "").strip()
            if not text:
                raise ValueError("a research question needs its text: /research which heat pumps work below -20 °C?")
            if not a.session.meta.get("title"):
                a.session.set(title=_title(text))
                threading.Thread(target=name_session, args=(app.model, a.session, text), daemon=True).start()
            queued = a.busy
            a.send(text, research=True)
            return self._json(200, {"ok": True, "queued": queued})
        if act == "btw":                          # {text, id}: a side question, answered aside (agent.btw)
            text = str(body.get("text") or "").strip()
            if not text:
                raise ValueError("a side question needs its text: /btw what does this function return?")
            bid = re.sub(r"[^\w-]", "", str(body.get("id") or ""))[:40] or secrets.token_hex(4)
            threading.Thread(target=a.btw, args=(text, bid), daemon=True, name="btw").start()
            return self._json(200, {"id": bid})
        if act == "compact":
            if a.busy:
                raise ValueError("the agent is working; stop it first")
            threading.Thread(target=a.compact_now, args=(body.get("focus") or "",), daemon=True).start()
            return self._json(200, {"ok": True})
        self._error(404, "no such action")

    # ---- the files a session made ----
    def _file(self, a, path: str, download: bool):
        f = session_file(a, path)
        if f is None or not f.is_file() or hidden_part(a, f):     # .git, .env and the like stay out of view, as in _view
            return self._error(404, "no such file in this session")
        if f.stat().st_size > 50_000_000:
            return self._error(413, "too large to show here")
        ctype = mimetypes.guess_type(f.name)[0] or ""
        if download:
            ctype = "application/octet-stream"
        elif ctype not in SAFE_TYPES:            # a page the agent wrote must never run as one of ours: shown as text
            ctype = "text/plain; charset=utf-8"
        name = urllib.parse.quote(f.name)
        # a PDF opens in the browser's own viewer, which refuses a sandboxed page: it gets a policy that loads nothing
        # from the document itself instead (the viewer is the browser's, not this origin's)
        csp = ("default-src 'none'; object-src 'self'" if ctype == "application/pdf" else
               "sandbox; default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'")
        extra = {"Content-Security-Policy": csp, "Accept-Ranges": "bytes",
                 "Content-Disposition": f"{'attachment' if download else 'inline'}; filename*=UTF-8''{name}"}
        data, size = f.read_bytes(), f.stat().st_size
        part = None if download else byte_range(self.headers.get("Range") or "", size)
        if part == "bad":
            return self._send(416, b"", ctype, {"Content-Range": f"bytes */{size}"})
        if part:                                     # a part of it: a player seeking, or Safari, which plays only this way
            lo, hi = part
            extra["Content-Range"] = f"bytes {lo}-{hi}/{size}"
            return self._send(206, data[lo:hi + 1], ctype, extra)
        self._send(200, data, ctype, extra)

    def _view(self, a, path: str):
        """A file of the session served as itself, for the Files viewer's frame: a page with its styles, scripts and
        pictures. It runs walled off: sandboxed with no origin of its own (CSP sandbox, no allow-same-origin), so it
        can't read this app or call its API, even opened in a tab of its own."""
        f = session_file(a, path)
        if f is None or not f.is_file():
            return self._error(404, "no such file in this session")
        if hidden_part(a, f):
            return self._error(404, "no such file in this session")       # .git, .env and the like stay out of view
        if f.stat().st_size > 50_000_000:
            return self._error(413, "too large to show here")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "image/svg+xml"):
            ctype += "; charset=utf-8"
        data = f.read_bytes()
        if ctype.startswith("text/html"):
            data = with_pagestore(data)              # storage that works in the walled-off frame (web/pagestore.js)
        self._send(200, data, ctype, {
            "Content-Security-Policy": "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-forms allow-modals allow-downloads; "
                                       "default-src * data: blob: 'unsafe-inline' 'unsafe-eval'",
            "Referrer-Policy": "no-referrer"})

    def _zip(self, a):
        import io
        import zipfile
        files = [(shown, f) for shown, f in touched(a) if f.is_file()]
        if not files:
            return self._error(404, "this session has made no files")
        if sum(f.stat().st_size for _, f in files) > 500_000_000:   # built in memory: past this, open the folder instead
            return self._error(413, "this session's files are over 500 MB: open its folder instead")
        base = os.path.commonpath([str(f.parent) for _, f in files])
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for _, f in files:
                z.write(f, os.path.relpath(f, base))
        title = re.sub(r"[^\w.-]+", "-", a.session.meta.get("title") or a.session.id).strip("-")[:60] or "files"
        self._send(200, buf.getvalue(), "application/zip",
                   {"Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(title)}.zip"})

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


class NotFound(Exception):
    pass


SAFE_TYPES = {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp", "image/avif", "image/bmp",
              # sound and video: played by the page's own players, never run
              "audio/mpeg", "audio/wav", "audio/x-wav", "audio/ogg", "audio/opus", "audio/flac", "audio/x-flac", "audio/mp4",
              "audio/aac", "audio/webm", "video/mp4", "video/webm", "video/quicktime", "video/ogg"}
for _ext, _t in ((".opus", "audio/opus"), (".m4a", "audio/mp4"), (".flac", "audio/flac"), (".weba", "audio/webm")):
    mimetypes.add_type(_t, _ext)
EDITS = ("Write", "Edit", "MultiEdit")


def touched(a) -> list[tuple[str, Path]]:
    """The files the session wrote, edited or patched (and its subagents, which share its folder): as the agent named them,
    and where they are on this machine."""
    out, seen = [], set()
    def add(p):
        f = _host(a, p)
        if f is not None and f not in seen:
            seen.add(f)
            out.append((p, f))
    ok = {e["tool_use_id"] for e in a.session.events if e["kind"] == "tool_result" and not e.get("is_error")}
    for e in a.session.events:
        if e["kind"] != "assistant":
            continue
        for b in e.get("content") or []:
            if b.get("type") != "tool_use" or b.get("id") not in ok:
                continue
            inp = b.get("input") or {}
            if b["name"] in EDITS and inp.get("file_path"):
                add(inp["file_path"])
            elif b["name"] == "ApplyPatch":
                for m in re.finditer(r"^\*\*\* (?:Add|Update) File: (.+)$|^\*\*\* Move to: (.+)$", inp.get("patch", ""), re.M):
                    add((m.group(1) or m.group(2)).strip())
    return out


def files_now(a) -> list[dict]:
    """Where the session's files stand now: each it wrote or edited (gone, if a command deleted it), and in a sandbox,
    which is the session's own (or a chat's own folder, with no project), every file there, so what its commands made
    and the files sent to it show too."""
    out, seen = [], set()
    for shown, f in touched(a):
        seen.add(f)
        st = f.stat() if f.is_file() else None
        out.append({"path": shown, "exists": st is not None, "size": st.st_size if st else 0})
    kids = list(a.m.children_of(a))           # its subagents' files: they write in its folder, in their own logs
    while kids:
        k = kids.pop(0)
        kids += a.m.children_of(k)
        for shown, f in touched(k):
            if f in seen or not f.is_file():
                continue
            seen.add(f)
            out.append({"path": shown, "exists": True, "size": f.stat().st_size, "extra": True})
    own = a.sandbox.root if a.sandbox else None if a.session.meta.get("root") else scratch_of(a)   # a chat's own folder
    if own is not None and own.is_dir():                               # (its sandbox, or with no project its scratch): all of it
        n = 0
        for dirpath, dirs, names in os.walk(own):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "venv", ".venv"))
            for name in sorted(names):
                f = Path(dirpath, name)
                if f in seen or name.startswith("."):
                    continue
                n += 1
                if n > 400:
                    return out
                out.append({"path": a.sandbox.inside_path(f) if a.sandbox else str(f), "exists": True, "size": f.stat().st_size, "extra": True})
    return out


def _host(a, p: str, cwd: str | None = None) -> Path | None:
    cwd = cwd or a.session.meta.get("cwd") or str(Path.home())
    try:
        if a.sandbox:
            return a.sandbox.host_path(p, cwd)
        return Path(cwd, os.path.expanduser(p)).resolve()
    except Exception:
        return None


def byte_range(header: str, size: int):
    """A Range header's one byte range as (first, last), inclusive; None for no range (the whole file), "bad" for one
    past the end."""
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if not m or not (m[1] or m[2]):
        return None
    lo, hi = (int(m[1]), int(m[2]) if m[2] else size - 1) if m[1] else (max(0, size - int(m[2])), size - 1)
    hi = min(hi, size - 1)
    return "bad" if lo > hi else (lo, hi)


def save_uploads(a, files: list) -> list[dict]:
    """Files sent with a message, saved where the agent can read them: its sandbox's uploads/ folder, a chat's own folder's (where its Files show them), or, for a chat in
    a project, a folder of the agent's own (not the project, which they'd clutter). Small text ones are also read into
    the message, which saves the model a Read."""
    out = []
    for f in files[:20]:
        if not isinstance(f, dict) or not f.get("data"):
            continue
        name = re.sub(r"[^\w.\- ()+,@]", "_", os.path.basename(str(f.get("name") or "file")))[:120].strip(" .") or "file"
        data = base64.b64decode(f["data"])
        if a.sandbox:
            folder, shown = a.sandbox.root / "uploads", "/sandbox/uploads"
        elif not a.session.meta.get("root"):     # a chat with no project works in its own folder: there, in its Files
            folder = scratch_of(a) / "uploads"
            shown = str(folder)
        else:
            folder = HOME / "uploads" / a.session.id
            shown = str(folder)
        folder.mkdir(parents=True, exist_ok=True)
        stem, ext = os.path.splitext(name)
        n, dest = 1, folder / name
        while dest.exists():                     # the same name again: kept apart, not overwritten
            n += 1
            dest = folder / f"{stem}-{n}{ext}"
        dest.write_bytes(data)
        item = {"name": name, "path": f"{shown}/{dest.name}", "size": len(data), "type": str(f.get("type") or "")[:100]}
        if len(data) <= 20_000 and b"\0" not in data:
            try:
                item["text"] = data.decode("utf-8")
            except UnicodeDecodeError:
                pass
        out.append(item)
    return out


def device_of(ua: str) -> str:
    """ " on an iPhone": which kind of device a request came from, by its browser's name for itself (nothing more)."""
    for k, name in (("iPhone", "an iPhone"), ("iPad", "an iPad"), ("Android", "an Android phone"), ("Macintosh", "a Mac"),
                    ("Windows", "a Windows PC"), ("Linux", "a Linux computer")):
        if k in ua:
            return f" on {name}"
    return ""


def scratch_of(a) -> Path:
    """The chat's own scratch folder, ~/.basalt/agent/sandboxes/<id> (a subagent's: its parent's), which it may write
    to whatever its project (harness/permissions.py) and so may show."""
    return (HOME / "sandboxes" / (a.session.meta.get("parent") or a.session.id)).resolve()


def hidden_part(a, f: Path) -> bool:
    """A dot-file or one in a dot-folder (.git, .env), below the folder that holds it: the chat's sandbox, scratch folder
    or project. The folders above don't count (the scratch folder itself is under ~/.basalt); a file the chat wrote
    itself never is."""
    if any(f == g for _, g in touched(a)):
        return False
    if f.name == ".daydream-preview.png":       # the daydream's own picture of its piece (daydream.py), for the gallery
        return False
    for base in ([a.sandbox.root] if a.sandbox else []) + [scratch_of(a), Path(a.session.meta.get("root") or a.session.meta.get("cwd") or "/nonexistent").resolve()]:
        if base in f.parents:
            return any(x.startswith(".") for x in f.relative_to(base).parts)
    return any(x.startswith(".") for x in f.parts)


def session_file(a, p: str) -> Path | None:
    """A file this session may show: one it touched, or one in its own folder (its sandbox, or its project's root).
    A relative path is read from the working folder, and failing that from the folder the session started in: a reply
    written there links its files from there, and the working folder may have moved deeper since."""
    f = _host(a, p)
    if f is None:
        return None
    start = "/sandbox" if a.sandbox else a.session.meta.get("root")
    if not f.exists() and start and not os.path.isabs(os.path.expanduser(p)):
        g = _host(a, p, start)
        if g is not None and g.exists():
            f = g
    if any(f == g for _, g in touched(a)):
        return f
    if (HOME / "uploads" / a.session.id).resolve() in f.parents:   # the files sent with its messages
        return f
    if scratch_of(a) in f.parents:                # its own scratch folder, a project chat's too
        return f
    root = a.sandbox.root if a.sandbox else Path(a.session.meta.get("root") or a.session.meta.get("cwd") or "/nonexistent").resolve()
    return f if root in f.parents else None


TITLE_PROMPT = ("You name chat sessions. Reply with a title for the conversation that starts with the user's message: "
                "3 to 6 words, in the message's language, sentence case, saying what it is about. No quotes, no "
                "punctuation at the end, nothing else.")


def running_procs(manager) -> list[dict]:
    """Every background process still running, in every session (a subagent's under the session the user sees), newest
    first: what the page's Background list shows, so a server left running in an old session isn't forgotten."""
    out = []
    for a in list(manager.agents.values()):
        root = a
        while root.parent:
            root = root.parent
        for item in a.procs.running():
            out.append({"session": a.session.id, "root": root.session.id, "title": root.session.meta.get("title") or "Session",
                        "id": item["id"], "command": item["command"], "description": item["description"],
                        "pid": item["p"].pid, "started": item.get("started") or 0,
                        "sandbox": bool(item["sandbox"])})
        if a.parent and a.busy:              # a subagent at work (one in the foreground only for its card's step)
            m = a.session.meta
            out.append({"session": a.session.id, "root": root.session.id, "title": root.session.meta.get("title") or "Session",
                        "id": a.session.id, "kind": "agent", "command": m.get("title") or "Subagent",
                        "description": m.get("title") or "", "started": m.get("created") or 0,
                        "sandbox": bool(m.get("sandbox")), "step": _last_step(a.session),
                        "foreground": a.cancel is a.parent.cancel})
    return sorted(out, key=lambda x: -x["started"])


def _last_step(session) -> dict | None:
    """What an agent is doing now, for its card: its latest tool call (the input cut short), or thinking/writing."""
    for e in reversed(session.events[-40:]):
        if e.get("kind") != "assistant":
            continue
        for b in reversed(e.get("content") or []):
            if b.get("type") == "tool_use":
                inp = {k: (v[:300] if isinstance(v, str) else v) for k, v in (b.get("input") or {}).items()
                       if isinstance(v, (str, int, float, bool))}
                return {"name": b.get("name"), "input": inp}
            if b.get("type") == "text" and (b.get("text") or "").strip():
                return {"name": "", "text": "writing its report"}
            if b.get("type") == "thinking":
                return {"name": "", "text": "thinking"}
    return None


def search_chats(store, query: str, limit: int = 30) -> list[dict]:
    """The sidebar's find past titles: chats whose conversation (what you and the agent said) holds every term, each
    term matched from the start of a word ("so" isn't found in "also"). Its snippet is from the message that best
    matches: the whole phrase if one has it, else the most terms. With it, where that is for the page to go to: `nth`,
    how many times the phrase came before in the chat, counting letters and numbers only (the page matches its own text
    the same way; Markdown and punctuation fall out). Chats with the whole phrase first, then newest first."""
    from harness.tools.agentic import _event_text
    terms = [t for t in query.lower().split() if t][:8]
    if not terms or max(len(t) for t in terms) < 2:
        return []
    pats = [re.compile(r"(?<![^\W_])" + re.escape(t)) for t in terms]
    flat = lambda x: "".join(ch for ch in x.lower() if ch.isalnum())
    phrase = flat(" ".join(terms))
    out = []
    for s in list(store.sessions.values()):
        m = s.meta
        if m.get("hidden") or m.get("parent") or m.get("archived"):
            continue
        title = (m.get("title") or "").lower()
        found = {i for i, p in enumerate(pats) if p.search(title)}
        best, seen = None, 0                      # (score, text, nth, seq); seen: the phrase so far in the chat
        for e in list(s.events):
            if e["kind"] not in ("user", "assistant"):
                continue
            text = _event_text(e, False)
            if not text:
                continue
            low = text.lower()
            have = [i for i, p in enumerate(pats) if p.search(low)]
            found.update(have)
            f = flat(text)
            whole = phrase in f
            score = (2, 0) if whole else (1, len(have)) if have else None
            if score and (best is None or score > best[0]):
                best = (score, text, seen if whole else -1, e["seq"])
            seen += f.count(phrase)
        if len(found) < len(terms) or best is None:
            continue
        score, text, nth, seq = best
        low = text.lower()
        hit = re.search(r"\W*".join(re.escape(t) for t in terms), low) if score[0] == 2 else None
        if hit:
            i, j = hit.start(), hit.end()
        else:
            mm = next((p.search(low) for p in pats if p.search(low)), None)
            i, j = (mm.start(), mm.end()) if mm else (0, 0)
        a = max(0, i - 50)
        snip = ("…" if a else "") + " ".join(text[a:j + 110].split()) + ("…" if j + 110 < len(text) else "")
        out.append({"id": s.id, "title": m.get("title") or "", "snippet": snip, "updated": m.get("updated") or 0,
                    "seq": seq, "nth": nth, "whole": score[0] == 2})
    out.sort(key=lambda r: (not r["whole"], -r["updated"]))
    return out[:limit]


def with_pagestore(html: bytes) -> bytes:
    """A page for the Files viewer, with web/pagestore.js first in it (before its own scripts): just after <head>, else
    after <html> or the doctype, so it never lands ahead of the doctype (which would put the page in quirks mode)."""
    js = (Path(__file__).resolve().parent / "web" / "pagestore.js").read_bytes()
    tag = b"<script>" + js.replace(b"</script", b"<\\/script") + b"</script>"
    for pat in (rb"<head\b[^>]*>", rb"<html\b[^>]*>", rb"<!doctype[^>]*>"):
        m = re.search(pat, html[:4096], re.I)
        if m:
            return html[:m.end()] + tag + html[m.end():]
    return tag + html


def clean_title(t: str) -> str:
    """A model's title reply as a title: no thinking, one line, no quotes or markdown, no "Title:" in front."""
    t = re.sub(r"<think>.*?</think>", "", t, flags=re.S)
    t = re.sub(r"\s+", " ", t.strip().splitlines()[0] if t.strip() else "").strip(" \"'`*#.:")
    return re.sub(r"^(title|session)\s*:\s*", "", t, flags=re.I).strip(" \"'`*#.:")


DENIED: dict = {}                  # extension id -> (the key it asked with, when the user said no)
PAIRING: dict = {}                 # the extension asking to pair: its id (from its Origin), the key it chose, when it last asked


def set_ext_key(k: str):
    fd = os.open(HOME / "ext_key", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as w:
        w.write(k)


def ext_key() -> str:
    """The secret the Basalt Agent extension sends on every call (X-Basalt-Ext): it gets it from the agent's page, so another
    extension, or a page, can't pose as it. Kept across restarts; delete the file to unpair."""
    f = HOME / "ext_key"
    try:
        k = f.read_text().strip()
        if len(k) >= 32:
            return k
    except OSError:
        pass
    k = secrets.token_urlsafe(32)
    set_ext_key(k)
    return k


def name_session(model, session, text: str):
    """The session's title, from a one-shot call on what the first message is about; it replaces the stand-in only
    while nobody has renamed the session."""
    stand_in = session.meta.get("title")
    try:
        t = model.once(TITLE_PROMPT, f"The message:\n\n{text[:4000]}\n\nIts title:", max_tokens=24)
    except Exception:
        return
    t = clean_title(t)
    if t and len(t) <= 80 and session.meta.get("title") == stand_in:
        session.set(title=t, auto_title=t)


RETITLE_PROMPT = ("You name chat sessions. Below are the user's first messages in a conversation and its current title. "
                  "If the title still says what the conversation is about, reply exactly KEEP. If it does not (say the "
                  "first message was only a greeting, a test or small talk, and a later one says what they want), reply "
                  "with a better title: 3 to 6 words, in the messages' language, sentence case, about the real subject. "
                  "No quotes, no punctuation at the end, nothing else.")


def retitle_due(session) -> bool:
    """A 2nd or 3rd message, and the title is still the one the model gave (nobody, the agent included, renamed it)."""
    m = session.meta
    if m.get("titled") or not m.get("auto_title") or m.get("title") != m.get("auto_title"):
        return False
    users = sum(1 for e in session.events if e["kind"] == "user" and not e.get("subagent"))
    return 1 <= users <= 2


def rename_session(model, session, said: list[str]):
    """The title again, from the first few messages: KEEP leaves it; a new one replaces it while still the model's."""
    title = session.meta.get("title")
    msgs = "\n\n".join(f"Message {i + 1}:\n{t[:1500]}" for i, t in enumerate(said[:3]))
    try:
        t = model.once(RETITLE_PROMPT, f"{msgs}\n\nCurrent title: {title}\n\nYour reply:", max_tokens=24)
    except Exception:
        return
    t = clean_title(t)
    if not t or t.upper().startswith("KEEP") or len(t) > 80 or t == title:
        return
    if session.meta.get("title") == title and session.meta.get("auto_title") == title:
        session.set(title=t, auto_title=t)


REGEN_PROMPT = ("You name chat sessions. Below is a conversation, in short. Reply with a title for it: 3 to 6 words, in "
                "the conversation's language, sentence case, saying what it is mostly about. No quotes, no punctuation "
                "at the end, nothing else.")


def regen_title(model, session) -> str | None:
    """A new title from the whole conversation, asked for: it replaces whatever the title is, a rename included."""
    said = []
    for e in session.events:
        if e["kind"] == "user" and not e.get("subagent") and (e.get("text") or "").strip():
            said.append("User: " + e["text"].strip()[:800])
        elif e["kind"] == "assistant":
            t = " ".join(b.get("text", "") for b in e.get("content", []) if b.get("type") == "text").strip()
            if t:
                said.append("Assistant: " + t[:400])
    if not said:
        return None
    if len(said) > 16:                                   # the start says what it began as; the end, where it went
        said = said[:8] + ["…"] + said[-8:]
    try:
        t = model.once(REGEN_PROMPT, "\n\n".join(said) + "\n\nIts title:", max_tokens=24)
    except Exception:
        return None
    t = clean_title(t)
    if not t or len(t) > 80:
        return None
    session.set(title=t, auto_title=t)
    return t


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
    ap.add_argument("--host", default=os.environ.get("BASALT_AGENT_HOST", "127.0.0.1"),
                    help="the Basalt server passes /agent through to here; keep it on this machine")
    ap.add_argument("--port", type=int, default=int(os.environ.get("BASALT_AGENT_PORT", 8081)))
    ap.add_argument("--basalt", default=os.environ.get("BASALT_URL", "http://127.0.0.1:8080"),
                    help="the Basalt server the agent's models run on")
    a = ap.parse_args(argv)
    os.environ["BASALT_AGENT_PORT"] = str(a.port)     # its own address, for the page check (harness/pagecheck.py)
    app = App(a.basalt, a.port)
    from harness.routines import Scheduler
    app.scheduler = Scheduler(app)                # routines start their chats from here
    from harness.daydream import Daydreamer
    app.daydream = Daydreamer(app)                # its free time: things it makes while the user is away
    from harness import sandbox as _sbx              # sandboxes' /tmp: what sat a week untouched goes (sandbox.sweep_tmp)
    _sbx.start_sweeper(lambda sid: bool(getattr(app.manager.agents.get(sid), "busy", False)))
    from harness import push
    # no "is done" push when a turn ends (the user turned those off); push.asking still alerts a chat that waits for you
    push.attach(app.store)                         # its badge counts the chats (harness/push.py)
    Handler.app = app
    srv = Server((a.host, a.port), Handler)
    print(f"Basalt+ Agent on http://{a.host}:{a.port}; open it at /agent on the Basalt server", flush=True)
    for u in addresses(app.public_port):
        print(f"  {u}", flush=True)
    import signal

    def _term(*_):                              # `basalt agent stop` (systemd's SIGTERM) shuts down as Ctrl-C does
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _term)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.manager.shutdown()
        from harness import cbox, voice
        for stop in (cbox.stop, voice.stop):    # the voice workers, at once: a restart's new ones need their memory
            try:
                stop()
            except Exception:
                pass
        from harness import browser
        browser.close_all()                     # the headless Chromes and their profiles; in your Chrome, its own tabs


if __name__ == "__main__":
    main()
