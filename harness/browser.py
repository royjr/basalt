"""A headless Chrome for the agent's Browser tool, driven over the DevTools protocol (a WebSocket; spoken here with the
standard library, so nothing to install). One browser per chat, started on first use with a fresh profile of its own
(none of your cookies or logins), closed after a few idle minutes, when the chat is deleted, or when the agent stops.

Or, when you choose it in the agent's Settings (Browser), your own Chrome, the one open on this machine: each chat gets
a tab of its own there, signed in as you, closed when its browser closes; your other tabs are never touched. Chrome lets
a program in only once you turn on chrome://inspect/#remote-debugging ("Allow remote debugging for this browser
instance"), and asks you to allow the agent when it first connects; that one connection is kept in a small process of
its own (chrome_relay.py), shared by every chat and by the next agent after a restart, so it asks again only after
Chrome restarts.

The page is read as an outline: its title, address, visible text, and the things you can act on, each with a number the
model clicks or types into ([12]); a screenshot when it needs to see the page."""
from __future__ import annotations

import atexit
import base64
import json
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from harness.store import HOME

IDLE = 600                      # seconds unused before a chat's browser closes
CHROME_DIR = Path.home() / ".config" / "google-chrome"
SETTINGS = HOME / "browser.json"            # {"use": "fresh" or "chrome" (your own Chrome, through its remote debugging)}


def settings() -> dict:
    try:
        d = json.loads(SETTINGS.read_text())
    except (OSError, ValueError):
        d = {}
    return {"use": d.get("use") if d.get("use") in USES else "fresh", "extension": Ext.state()}


USES = ("fresh", "extension", "chrome", "off")


def save_settings(use: str):
    if use not in USES:
        raise ValueError("use: " + ", ".join(USES))
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps({"use": use}))
    close_all()                                     # browsers open now started from the old choice


def chrome_state() -> dict:
    """Your Chrome: open, and letting programs in (it writes DevToolsActivePort while remote debugging is on)."""
    running = subprocess.run(["pgrep", "-x", "chrome"], capture_output=True).returncode == 0
    return {"running": running, "debugging": running and (CHROME_DIR / "DevToolsActivePort").exists()}


class Ext:
    """Your Chrome through the Basalt Agent extension (harness/chrome-extension): the extension asks this agent for work
    (GET /api/ext/poll, a long poll) and posts each answer back (/api/ext/result). It drives a tab of the agent's own
    with chrome.debugger: Chrome shows a bar while it does, but asks nothing, so nothing waits on a dialog on this
    computer's screen. Only the extension reaches those endpoints: from this machine, with a chrome-extension:// Origin
    no web page can send, and never through the Basalt server, which other devices reach (harness/server.py)."""
    lock = threading.Lock()
    work: list[dict] = []
    waiting: dict[int, dict] = {}
    more = threading.Condition(lock)
    n = 0
    seen = 0.0
    version = ""
    stale = 0.0                 # when the extension from before pairing last called (it needs a reload)

    @classmethod
    def state(cls) -> dict:
        return {"connected": time.time() - cls.seen < 45, "version": cls.version,
                "stale": time.time() - cls.stale < 45 and time.time() - cls.seen > 45}

    @classmethod
    def ask(cls, cmd: str, args: dict, timeout: float = 30) -> dict:
        t0 = time.time()
        while not cls.state()["connected"] and time.time() - t0 < 10:   # just after a restart: it calls back within seconds
            time.sleep(0.2)
        if not cls.state()["connected"]:
            raise BrowserError("the Basalt Agent extension isn't connected: in Chrome, load it from Settings > Browser (or "
                               "switch the browser to Fresh there)")
        with cls.lock:
            cls.n += 1
            job = {"id": cls.n, "cmd": cmd, "args": args, "done": threading.Event()}
            cls.waiting[job["id"]] = job
            cls.work.append(job)
            cls.more.notify_all()
        try:
            if not job["done"].wait(timeout):
                raise BrowserError(f"the page did not answer in {timeout:.0f}s")
        finally:
            with cls.lock:
                cls.waiting.pop(job["id"], None)
                if job in cls.work:
                    cls.work.remove(job)
        if job.get("error"):
            raise BrowserError(job["error"])
        return job.get("result") or {}

    reload_asked = 0.0
    shot_lock, shot_at = threading.Lock(), 0.0

    @staticmethod
    def disk_version() -> str:
        try:
            return json.loads((Path(__file__).parent / "chrome-extension" / "manifest.json").read_text())["version"]
        except (OSError, ValueError, KeyError):
            return ""

    @classmethod
    def poll(cls, version: str, wait: float = 20) -> list[dict]:
        """The extension's long poll: the work waiting for it, or nothing after `wait` seconds. An extension older than
        its files here is asked to reload them (one that knows how: 1.13 on), at most once a minute."""
        cls.seen, cls.version = time.time(), version[:20]
        vt = lambda v: tuple(int(x) for x in re.findall(r"\d+", v or "")[:4])
        disk = cls.disk_version()
        if disk and version and vt(version) < vt(disk) and vt(version) >= (1, 13) and time.time() - cls.reload_asked > 60:
            cls.reload_asked = time.time()
            return [{"id": 0, "cmd": "reload", "args": {}}]
        with cls.lock:
            if not cls.work:
                cls.more.wait(wait)
            jobs, cls.work[:] = cls.work[:], []
        cls.seen = time.time()
        return [{"id": j["id"], "cmd": j["cmd"], "args": j["args"]} for j in jobs]

    @classmethod
    def result(cls, jid: int, result=None, error: str = ""):
        with cls.lock:
            job = cls.waiting.get(int(jid))
        if job:
            job["result"], job["error"] = result, error
            job["done"].set()


class _Chrome:
    """The one connection to your Chrome (each connection asks you to allow it, so all chats share this one)."""
    ws = None
    lock = threading.Lock()            # one call at a time on the connection
    connecting = threading.Lock()      # one connect at a time: Chrome asks you once, not once per chat
    n = 0
    stale: set[str] = set()            # tabs of ours left when a connection went: closed on the next one

    @classmethod
    def get(cls) -> "_WS":
        with cls.connecting:
            if cls.ws is None:
                cls._connect()
            return cls.ws

    @classmethod
    def _connect(cls):
        st = chrome_state()
        if not st["running"]:
            raise BrowserError("your Chrome isn't open on this machine; open it, or switch the agent to a fresh browser in Settings")
        if not st["debugging"]:
            raise BrowserError("your Chrome isn't letting the agent in: in Chrome open chrome://inspect/#remote-debugging and "
                               "turn on remote debugging for this browser (or switch to a fresh browser in Settings)")
        # the connection lives in a relay process of its own, so restarting the agent doesn't make Chrome ask again
        from harness import chrome_relay as relay
        if not relay.running():
            subprocess.Popen([sys.executable, "-m", "harness.chrome_relay"], cwd=str(Path(__file__).resolve().parent.parent),
                             stdin=subprocess.DEVNULL, stdout=open(relay.LOG, "w"), stderr=subprocess.STDOUT,
                             start_new_session=True)
            end = time.time() + 125                          # Chrome asks you, on this machine's screen
            while not relay.running():
                if time.time() > end:
                    raise BrowserError("Chrome didn't let the agent in; it asks on this machine's screen: allow it there, "
                                       "then try again")
                time.sleep(0.3)
                try:
                    why = relay.LOG.read_text()
                except OSError:
                    why = ""
                if "could not connect" in why:
                    raise BrowserError(f"Chrome didn't let the agent in ({why.strip().split(': ', 1)[-1]}); allow it on this "
                                       "machine's screen, then try again")
        try:
            ws = relay.Client()
        except OSError as e:
            raise BrowserError(f"couldn't reach the connection to your Chrome ({e}); try again")
        cls.ws = ws
        for t in list(cls.stale):           # the tabs an earlier connection left open in your window
            cls.stale.discard(t)
            try:
                cls._call_raw("Target.closeTarget", {"targetId": t})
            except Exception:
                pass

    @classmethod
    def _call_raw(cls, method: str, params: dict, timeout: float = 5):
        with cls.lock:
            cls.n += 1
            mid = cls.n
            cls.ws.sock.settimeout(timeout)
            cls.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                if json.loads(cls.ws.recv()).get("id") == mid:
                    return

    @classmethod
    def drop(cls):
        if cls.ws is not None:
            try:
                cls.ws.close()
            except Exception:
                pass
        cls.ws = None
CHROMES = ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser")


class BrowserError(Exception):
    pass


# ---- a WebSocket client, as much of RFC 6455 as DevTools needs ----
class _WS:
    def __init__(self, url: str, timeout: float = 30):
        u = urlsplit(url)
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        self.sock.sendall((f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise BrowserError("the browser closed the connection")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise BrowserError("the browser refused the connection")
        self.buf = head.split(b"\r\n\r\n", 1)[1]

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(max(65536, n - len(self.buf)))
            if not chunk:
                raise BrowserError("the browser closed the connection")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, text: str):
        data = text.encode()
        mask = secrets.token_bytes(4)
        n = len(data)
        head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536
                                else bytes([0x80 | 127]) + struct.pack(">Q", n))
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self) -> str:
        parts = []
        while True:
            b0, b1 = self._read(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(n)
            op = b0 & 0x0F
            if op == 0x8:
                raise BrowserError("the browser closed the connection")
            if op == 0x9:                                   # ping: answered, then on to the message
                continue
            if op in (0x1, 0x2, 0x0):
                parts.append(payload)
                if b0 & 0x80:
                    return b"".join(parts).decode("utf-8", "replace")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


# ---- the page outline: numbered things to act on, the text to read ----
OUTLINE_JS = r"""
(() => {
  const seen = new Set(), out = [], max = 25000;
  let n = 0, text = "";
  document.querySelectorAll('[data-bref]').forEach(e => e.removeAttribute('data-bref'));
  const visible = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > 0.05; };
  const label = e => (e.getAttribute('aria-label') || e.innerText || e.value || e.placeholder || e.title || e.alt || e.name || '')
    .replace(/\s+/g, ' ').trim().slice(0, 80);
  const act = 'a[href], button, input:not([type=hidden]), textarea, select, [role=button], [role=link], [role=checkbox], [role=tab], [role=menuitem], [contenteditable=true], summary';
  const near = [], far = [], vh = innerHeight;
  for (const e of document.querySelectorAll(act)) {
    if (n >= 4000) break;
    if (!visible(e) || seen.has(e)) continue;
    seen.add(e); n++; e.setAttribute('data-bref', n);
    const tag = e.tagName.toLowerCase(), type = e.type ? ` ${e.type}` : '';
    let what = tag === 'a' ? 'link' : tag === 'input' ? `input${type}` : tag === 'textarea' ? 'textbox' : tag === 'select' ? 'select' : e.getAttribute('role') || tag;
    let extra = '';
    if (tag === 'a') { try { extra = ' -> ' + new URL(e.href).pathname.slice(0, 60); } catch (_) {} }
    if (tag === 'input' || tag === 'textarea') extra = !e.value ? '' : (e.type === 'password' || /cc-|one-time-code|current-password|new-password/.test(e.autocomplete || '')) ? ' = (filled, hidden)' : ` = "${String(e.value).slice(0, 40)}"`;
    if (tag === 'select') extra = ` = "${(e.selectedOptions[0] || {}).text || ''}"`;
    if (e.checked) extra += ' (checked)';
    if (e.disabled) extra += ' (disabled)';
    const r = e.getBoundingClientRect(), line = `[${n}] ${what} "${label(e)}"${extra}`;
    (r.bottom > -vh * 0.5 && r.top < vh * 1.5 ? near : far).push(line);
  }
  // what is on screen (and half a screen around it) first, in page order; the rest after, up to 300 lines
  out.push(...near.slice(0, 300));
  if (out.length < 300) out.push(...far.slice(0, 300 - out.length));
  const hidden = n - out.length;
  if (hidden > 0) out.push(`(${hidden} more off screen: find {text} reaches them, or scroll)`);
  text = (document.body ? document.body.innerText : '').replace(/\n{3,}/g, '\n\n').trim();
  return JSON.stringify({ title: document.title, url: location.href, text: text.slice(0, max), cut: text.length > max,
    actions: out, scroll: Math.round(scrollY), height: document.documentElement.scrollHeight, view: innerHeight });
})()
"""


KEYS = {"enter": ("Enter", "Enter", 13), "return": ("Enter", "Enter", 13), "tab": ("Tab", "Tab", 9),
        "escape": ("Escape", "Escape", 27), "esc": ("Escape", "Escape", 27), "backspace": ("Backspace", "Backspace", 8),
        "delete": ("Delete", "Delete", 46), "space": (" ", "Space", 32), "arrowup": ("ArrowUp", "ArrowUp", 38),
        "arrowdown": ("ArrowDown", "ArrowDown", 40), "arrowleft": ("ArrowLeft", "ArrowLeft", 37),
        "arrowright": ("ArrowRight", "ArrowRight", 39), "pageup": ("PageUp", "PageUp", 33),
        "pagedown": ("PageDown", "PageDown", 34), "home": ("Home", "Home", 36), "end": ("End", "End", 35)}

# the cursor drawn on the page when the user watches (Browser._cursor): the logo's ember, gliding, with a ripple
CURSOR_JS = r"""
(() => {
  const X = %s, Y = %s, PRESS = %s;
  let host = window.__basaltCursor;
  if (!host || !host.isConnected) {
    host = document.createElement('basalt-cursor');
    host.style.cssText = 'position:fixed;left:0;top:0;width:0;height:0;z-index:2147483647;pointer-events:none';
    const root = host.attachShadow({ mode: 'closed' });
    root.innerHTML = `<style>
      .c{position:fixed;left:0;top:0;width:30px;height:30px;transition:transform .28s cubic-bezier(.3,.7,.3,1),opacity .4s;
         filter:drop-shadow(0 1px 2px rgba(0,0,0,.45));will-change:transform}
      .r{position:fixed;left:0;top:0;width:34px;height:34px;margin:-17px 0 0 -17px;border-radius:50%%;border:2px solid #F2662B;
         opacity:0;pointer-events:none}
      .r.go{animation:rp .45s ease-out}
      @keyframes rp{from{transform:var(--p) scale(.3);opacity:.9}to{transform:var(--p) scale(1.4);opacity:0}}
    </style><svg class="c" viewBox="0 0 22 22"><path d="M3 2l15 7.5-6.2 1.6-3 5.9z" fill="#F2662B" stroke="#fff" stroke-width="1.5" stroke-linejoin="round"/></svg><div class="r"></div>`;
    host._c = root.querySelector('.c'); host._r = root.querySelector('.r');
    host._c.style.transform = `translate(${innerWidth / 2}px,${innerHeight / 2}px)`;
    (document.body || document.documentElement).appendChild(host);
    window.__basaltCursor = host;
  }
  const c = host._c, r = host._r;
  c.style.opacity = '1';
  void c.offsetWidth;
  c.style.transform = `translate(${X - 3}px,${Y - 2}px)`;
  clearTimeout(host._fade); host._fade = setTimeout(() => c.style.opacity = '0', 4000);
  return new Promise(done => setTimeout(() => {
    if (PRESS) { r.style.setProperty('--p', `translate(${X}px,${Y}px)`); r.classList.remove('go'); void r.offsetWidth; r.classList.add('go'); }
    done(true);
  }, 290));
})()
"""


class Browser:
    def __init__(self, use: str = "fresh"):
        self.mine = use == "chrome"
        self.shown = self.mine           # in the user's Chrome they can watch it
        self.session = self.target = self.proc = None
        self.n, self.used = 0, time.time()
        if self.mine:
            self._attach()
            return
        exe = next((shutil.which(c) for c in CHROMES if shutil.which(c)), None)
        if not exe:
            raise BrowserError("no Chrome or Chromium on this machine")
        self.profile = tempfile.mkdtemp(prefix="basalt-browser-")
        self.proc = subprocess.Popen(
            [exe, "--headless=new", "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
             f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check", "--disable-gpu",
             "--disable-extensions", "--disable-background-networking", "--disable-sync", "--mute-audio",
             "--hide-scrollbars", "--window-size=1280,900", "about:blank"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
        try:
            self._connect()
        except Exception as e:                      # nothing left running, nor its profile, when it can't start
            self.close()
            raise e if isinstance(e, BrowserError) else BrowserError(f"Chrome did not start ({type(e).__name__}: {e})")

    def _connect(self):
        import select
        port, buf, t0 = None, "", time.time()
        fd = self.proc.stderr.fileno()
        while time.time() - t0 < 20 and not port:    # a deadline even when Chrome says nothing at all
            if not select.select([fd], [], [], 0.5)[0]:
                if self.proc.poll() is not None:
                    break
                continue
            chunk = os.read(fd, 65536).decode("utf-8", "replace")
            if not chunk:
                break
            buf += chunk
            m = re.search(r"DevTools listening on ws://127\.0\.0\.1:(\d+)/", buf)
            port = int(m.group(1)) if m else None
        if not port:
            raise BrowserError("Chrome did not start")
        threading.Thread(target=self._drain, daemon=True).start()
        self.port = port
        pages = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10).read())
        page = next((p for p in pages if p.get("type") == "page"), None)
        if page is None:
            raise BrowserError("Chrome started without a page")
        self.ws, self.page_id = _WS(page["webSocketDebuggerUrl"]), page["id"]
        self.lock = threading.Lock()
        self.n = 0
        self.used = time.time()
        self.call("Page.enable")
        self._page_setup()

    def _page_setup(self):
        try:
            self.call("Page.setDownloadBehavior", {"behavior": "deny"})    # nothing saved to this machine from a page
        except BrowserError:
            pass
        self.call("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 900, "deviceScaleFactor": 1, "mobile": False})

    # ---- its own tabs: a list of handles, one of them in use (the one every call goes to) ----
    def _handle(self):
        return (self.target, self.session) if self.mine else (self.ws, self.page_id)

    def _use(self, h):
        if self.mine:
            self.target, self.session = h
        else:
            self.ws, self.page_id = h

    def _make(self):
        """A new blank tab, in use from now on."""
        if self.mine:
            self.target = self.call("Target.createTarget", {"url": "about:blank", "background": True})["targetId"]
            self.session = self.call("Target.attachToTarget", {"targetId": self.target, "flatten": True})["sessionId"]
            self.call("Page.enable")
            for m, p in (("Page.setDownloadBehavior", {"behavior": "deny"}), ("Emulation.setFocusEmulationEnabled", {"enabled": True})):
                try:
                    self.call(m, p)
                except BrowserError:
                    pass
            return
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/json/new?about:blank", method="PUT")
        page = json.loads(urllib.request.urlopen(req, timeout=10).read())
        self.ws, self.page_id = _WS(page["webSocketDebuggerUrl"]), page["id"]
        self.call("Page.enable")
        self._page_setup()

    def _drop(self, h):
        if self.mine:
            try:
                self.call("Target.closeTarget", {"targetId": h[0]}, 10)
            except BrowserError:
                pass
            return
        try:
            h[0].close()
        except Exception:
            pass
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/close/{h[1]}", timeout=5).read()
        except Exception:
            pass

    def _tabs(self) -> list[dict]:
        """Its tabs, the one in use among them (a tab a click opened, followed into, is added here)."""
        if not hasattr(self, "tab_list"):
            self.tab_list = []
        h = self._handle()
        if not any(t["h"] == h for t in self.tab_list):
            self.tab_list.append({"h": h, "url": "", "title": ""})
        return self.tab_list

    def cur_tab(self) -> int:
        h = self._handle()
        return next(i for i, t in enumerate(self._tabs()) if t["h"] == h)

    def _note_tab(self):
        """The tab in use's address and title, kept for the list while another is in use."""
        try:
            url, title = self.js("[location.href, document.title]", 5) or ["", ""]
            t = self._tabs()[self.cur_tab()]
            t["url"], t["title"] = url, title
        except (BrowserError, StopIteration):
            pass

    def tab_info(self) -> list[dict]:
        self._note_tab()
        cur = self.cur_tab()
        return [{"n": i + 1, "title": t["title"], "url": t["url"], "current": i == cur} for i, t in enumerate(self._tabs())]

    def new_tab(self, url: str):
        self._note_tab()
        self._make()
        self._tabs()
        self._live_meta = None
        self.open(url)

    def switch_tab(self, n: int):
        ts = self._tabs()
        if not 1 <= n <= len(ts):
            raise BrowserError(f"no tab {n}: there are {len(ts)}")
        self._note_tab()
        self._use(ts[n - 1]["h"])
        self._live_meta = None

    def close_tab(self, n: int):
        ts = self._tabs()
        if not 1 <= n <= len(ts):
            raise BrowserError(f"no tab {n}: there are {len(ts)}")
        if len(ts) == 1:
            raise BrowserError("that's its only tab: close the browser instead")
        cur = self.cur_tab()
        h = ts[n - 1]["h"]
        if n - 1 == cur:                                    # the one in use: the next one (or the one before) instead
            self.switch_tab(n + 1 if n < len(ts) else n - 1)
        ts.remove(ts[n - 1])
        self._drop(h)

    def _attach(self):
        """A tab of its own in your Chrome, in the background of your window, driven through the shared connection."""
        self.ws, self.lock = _Chrome.get(), _Chrome.lock
        try:
            self.target = self.call("Target.createTarget", {"url": "about:blank", "background": True})["targetId"]
            self.session = self.call("Target.attachToTarget", {"targetId": self.target, "flatten": True})["sessionId"]
            self.call("Page.enable")
        except BrowserError:
            self.close()                                    # a tab made but not usable: not left in your window
            raise
        for m, p in (("Page.setDownloadBehavior", {"behavior": "deny"}),   # nothing saved to this machine from a page
                     ("Emulation.setFocusEmulationEnabled", {"enabled": True})):   # a background tab still draws
            try:
                self.call(m, p)
            except BrowserError:
                pass

    def alive(self) -> bool:
        if self.mine:
            return _Chrome.ws is self.ws and self.ws is not None
        return self.proc.poll() is None

    def _drain(self):
        try:
            for _ in self.proc.stderr:
                pass
        except (OSError, ValueError):
            pass

    def call(self, method: str, params: dict | None = None, timeout: float = 30) -> dict:
        with self.lock:
            if self.mine:
                _Chrome.n += 1
                mid = _Chrome.n
            else:
                self.n += 1
                mid = self.n
            msg = {"id": mid, "method": method, "params": params or {}}
            if self.session and not method.startswith("Target."):
                msg["sessionId"] = self.session
            try:
                self.ws.sock.settimeout(timeout)
                self.ws.send(json.dumps(msg))
            except OSError:
                if self.mine and _Chrome.ws is self.ws:     # only its own: a newer connection another chat made stays
                    _Chrome.drop()
                raise BrowserError("the connection to the browser went")
            end = time.monotonic() + timeout   # other tabs' events keep the shared socket busy: a deadline of its own
            while True:
                if time.monotonic() > end:
                    raise BrowserError(f"the page did not answer in {timeout:.0f}s")
                try:
                    msg = json.loads(self.ws.recv())
                except socket.timeout:
                    raise BrowserError(f"the page did not answer in {timeout:.0f}s")
                except (OSError, BrowserError):
                    if self.mine and _Chrome.ws is self.ws:
                        _Chrome.drop()
                    raise BrowserError("the connection to the browser went")
                if msg.get("id") == mid:
                    if "error" in msg:
                        raise BrowserError(msg["error"].get("message", "error"))
                    return msg.get("result", {})

    def js(self, expr: str, timeout: float = 30):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout)
        if r.get("exceptionDetails"):
            raise BrowserError("the page's script failed: " + str(r["exceptionDetails"].get("text", "")))
        return r.get("result", {}).get("value")

    def settle(self, timeout: float = 15):
        """Wait for the page to load and go quiet a moment (a click may start a navigation, or only redraw). Its words
        are there once it is "interactive": past a second and a half of that, the pictures, ads and trackers still
        loading (on a slow site, many seconds of them) aren't waited for."""
        time.sleep(0.15)
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                state = self.js("document.readyState", 5)
                if state == "complete" or (state == "interactive" and time.time() - t0 > 1.5):
                    break
            except BrowserError:
                pass
            time.sleep(0.1)
        time.sleep(0.2)

    # ---- what the tool does ----
    def open(self, url: str):
        try:
            before = self.js("location.href", 3) or ""
        except BrowserError:
            before = ""
        r = self.call("Page.navigate", {"url": url}, 45)
        err = r.get("errorText")
        if err == "net::ERR_ABORTED":
            # Chrome says this when the site's own script or redirect took the load over (common on shops): the page
            # it went to is often there and fine. It counts as opened when a page did load.
            self.settle()
            try:
                now = self.js("location.href", 5) or ""
            except BrowserError:
                now = ""
            if now.startswith(("http://", "https://")) and now != before:
                return
        if err:
            raise BrowserError(f"could not open {url}: {err}"
                               + (" (the site stopped the load: it may need a moment, or turn away automated browsers)"
                                  if err == "net::ERR_ABORTED" else ""))
        self.settle()

    def outline(self) -> dict:
        return json.loads(self.js(OUTLINE_JS))

    def _point(self, ref: int) -> tuple[float, float]:
        r = self.js(f"""(() => {{ const e = document.querySelector('[data-bref="{int(ref)}"]'); if (!e) return null;
            e.scrollIntoView({{block: 'center', inline: 'center'}}); const b = e.getBoundingClientRect();
            return [b.left + b.width / 2, b.top + b.height / 2]; }})()""")
        if not r:
            raise BrowserError(f"no element [{ref}] on the page now: take a new snapshot")
        return r

    shown = False                    # the user watches this browser (a tab in their Chrome): show where it clicks

    def _input(self, method: str, params: dict, wait: float = 6):
        """A mouse or key event. Chrome answers when the page has handled it; a page that opens a dialog or blocks its
        own thread holds the answer, so after a few seconds the agent goes on (the event was delivered)."""
        try:
            self.call(method, params, wait)
        except BrowserError as e:
            if "did not answer" not in str(e) and "timed out" not in str(e):
                raise

    def _cursor(self, x: float, y: float, press: bool = True):
        """A cursor drawn on the page that glides to the point and ripples on a click (in a closed shadow root, so the
        page's own styles and scripts don't touch it); it fades a few seconds after the last move."""
        if not self.shown:
            return
        try:
            self.js(CURSOR_JS % (float(x), float(y), "true" if press else "false"), 5)
        except BrowserError:
            pass

    def click(self, ref: int):
        x, y = self._point(ref)
        self.click_at(x, y)

    def click_at(self, x: float, y: float):
        self._cursor(x, y)
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            # the move's answer is not waited for: in a window of the user's Chrome that isn't in front, Chrome holds it
            # until the window next draws (5 s a click), while the press and release after it answer at once
            self._input("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1},
                        0.3 if kind == "mouseMoved" else 6)
        self.settle()

    def hover(self, ref: int):
        x, y = self._point(ref)
        self._cursor(x, y, False)
        self._input("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        time.sleep(0.3)

    def key(self, keys: str):
        """Keys as a person presses them: "Enter", "Escape", "Tab", "ArrowDown", "PageDown", "ctrl+a", "shift+Tab"."""
        for combo in keys.split():
            *mods, k = combo.split("+")
            bits = sum({"alt": 1, "ctrl": 2, "control": 2, "meta": 4, "cmd": 4, "shift": 8}.get(m.lower(), 0) for m in mods)
            name = KEYS.get(k.lower(), (k, k, ord(k.upper()) if len(k) == 1 else 0))
            for kind in ("keyDown", "keyUp"):
                p = {"type": kind, "key": name[0], "code": name[1], "windowsVirtualKeyCode": name[2], "modifiers": bits}
                if kind == "keyDown" and len(name[0]) == 1 and not bits & 6:
                    p["text"] = name[0]
                elif kind == "keyDown" and name[0] == "Enter":
                    p["text"] = "\r"
                self._input("Input.dispatchKeyEvent", p)
        self.settle(5)

    def find(self, text: str) -> list[str]:
        """Numbered elements (from the latest outline) whose label or address has these words, anywhere on the page."""
        return self.js(f"""(() => {{ const q = {json.dumps(text.lower())}.split(/\\s+/).filter(Boolean), out = [];
            for (const e of document.querySelectorAll('[data-bref]')) {{
              const l = ((e.getAttribute('aria-label') || e.innerText || e.value || e.placeholder || e.title || e.alt || '') + ' ' + (e.href || '')).replace(/\\s+/g, ' ');
              if (q.every(w => l.toLowerCase().includes(w))) out.push(`[${{e.dataset.bref}}] ${{e.tagName.toLowerCase() === 'a' ? 'link' : e.tagName.toLowerCase()}} "${{l.trim().slice(0, 120)}}"`);
              if (out.length >= 40) break; }}
            if (!out.length) {{     // no link or button says it: the text itself (a menu that opens on hover, a label), numbered
              let n = Math.max(0, ...[...document.querySelectorAll('[data-bref]')].map(e => +e.dataset.bref));
              const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
              for (let t; (t = w.nextNode()) && out.length < 20;) {{
                const e = t.parentElement, l = (t.textContent || '').replace(/\\s+/g, ' ').trim();
                if (!e || !l || l.length > 200 || e.dataset.bref || !q.every(x => l.toLowerCase().includes(x))) continue;
                const r = e.getBoundingClientRect(); if (r.width < 1 || r.height < 1) continue;
                e.setAttribute('data-bref', ++n); out.push(`[${{n}}] text "${{l.slice(0, 120)}}"`);
              }}
            }}
            return out; }})()""") or []

    def run_js(self, code: str):
        # a script's value comes back as JSON: a window, an element or a promise that never settles would hold the
        # answer, so it is turned to text in the page and given 10 seconds
        wrapped = (f"(async () => {{ let v = await (async () => ({code}))(); if (typeof v === 'function') v = await v(); try {{ if (v instanceof Node) return (v.outerHTML || v.textContent || '').slice(0, 5000); return v === undefined ? null : "
                   f"JSON.parse(JSON.stringify(v)); }} catch (_) {{ return String(v); }} }})()")
        try:
            r = self.call("Runtime.evaluate", {"expression": wrapped, "returnByValue": True, "awaitPromise": True,
                                               "userGesture": True, "timeout": 10000}, 12)
        except BrowserError as e:
            if "did not answer" in str(e):
                raise BrowserError("the script ran over 10 seconds (or opened a window, which holds the answer): it may have "
                                   "run in part")
            raise
        if r.get("exceptionDetails") and "SyntaxError" in str(r["exceptionDetails"]):   # statements, not an expression
            r = self.call("Runtime.evaluate", {"expression": f"(async () => {{ {code} }})()", "returnByValue": True,
                                               "awaitPromise": True, "userGesture": True, "timeout": 10000}, 12)
        if r.get("exceptionDetails"):
            d = r["exceptionDetails"]
            raise BrowserError("the script failed: " + str((d.get("exception") or {}).get("description") or d.get("text", "")))
        return r.get("result", {}).get("value", r.get("result", {}).get("description"))

    def view_scale(self) -> float:
        """CSS pixels per screenshot pixel (a screenshot is in device pixels: twice as many on a sharp screen)."""
        try:
            return 1 / float(self.js("devicePixelRatio", 5) or 1)
        except (BrowserError, TypeError, ValueError):
            return 1.0

    def type(self, ref: int, text: str, submit: bool):
        self._point(ref)
        self.js(f"""(() => {{ const e = document.querySelector('[data-bref="{int(ref)}"]'); e.focus();
            if ('value' in e && e.tagName !== 'SELECT') {{ e.value = ''; e.dispatchEvent(new Event('input', {{bubbles: true}})); }} }})()""")
        if text:
            self.call("Input.insertText", {"text": text})
        if submit:
            for kind in ("keyDown", "keyUp"):
                self._input("Input.dispatchKeyEvent", {"type": kind, "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13,
                                                     **({"text": "\r"} if kind == "keyDown" else {})})
        self.settle()

    def select(self, ref: int, option: str):
        ok = self.js(f"""(() => {{ const e = document.querySelector('[data-bref="{int(ref)}"]'); if (!e || e.tagName !== 'SELECT') return false;
            const o = [...e.options].find(o => o.text.trim() === {json.dumps(option)} || o.value === {json.dumps(option)});
            if (!o) return false; e.value = o.value; e.dispatchEvent(new Event('change', {{bubbles: true}})); return true; }})()""")
        if not ok:
            raise BrowserError(f"[{ref}] is not a list with the option {option!r}")
        self.settle(5)

    def scroll(self, down: bool):
        self.js(f"window.scrollBy(0, {'' if down else '-'}innerHeight * 0.85)")
        time.sleep(0.4)

    def back(self):
        self.js("history.back()")
        self.settle()

    def screenshot(self, full: bool = False) -> bytes:
        r = self.call("Page.captureScreenshot", {"format": "jpeg", "quality": 70, "captureBeyondViewport": full}, 45)
        return base64.b64decode(r["data"])

    def close(self):
        if self.mine and len(self._tabs()) > 1:   # its other tabs first, then the one in use as before
            for t in [t for t in self.tab_list if t["h"] != self._handle()]:
                self._drop(t["h"])
        if self.mine:                                       # only its own tab; the connection stays for the others
            if self.target and _Chrome.ws is self.ws and self.ws is not None:
                try:
                    self.call("Target.closeTarget", {"targetId": self.target}, 10)
                    return
                except BrowserError:
                    pass
            if self.target:
                _Chrome.stale.add(self.target)              # its connection went: closed when the next one comes
            return
        try:
            self.ws.close()
        except Exception:
            pass
        try:
            os.killpg(self.proc.pid, 15)
            self.proc.wait(5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        shutil.rmtree(self.profile, ignore_errors=True)


# ---- one per chat ----
_open: dict[str, Browser] = {}
_lock = threading.Lock()


class ExtBrowser(Browser):
    """The Browser tool's page, in a tab of your Chrome driven by the extension (Ext)."""
    mine = True
    shown = True

    def __init__(self):
        r = Ext.ask("open", {}, 40)
        self.tab = r["tab"]
        if r.get("why"):
            print(f"browser: Chrome gave no window of its own, a tab instead: {r['why']}", file=sys.stderr)      # just after a restart of the agent, the extension takes a moment to call back
        self.n, self.used = 0, time.time()
        for m, p in (("Page.enable", {}), ("Page.setDownloadBehavior", {"behavior": "deny"}),
                     ("Emulation.setFocusEmulationEnabled", {"enabled": True})):   # a background tab still draws
            try:
                self.call(m, p)
            except BrowserError:
                pass

    def _handle(self):
        return self.tab

    def _setup(self):
        for m, p in (("Page.enable", {}), ("Page.setDownloadBehavior", {"behavior": "deny"}),
                     ("Emulation.setFocusEmulationEnabled", {"enabled": True})):
            try:
                self.call(m, p)
            except BrowserError:
                pass

    def _use(self, h):
        self.tab = h
        try:
            Ext.ask("show", {"tab": h}, 10)               # in front in its window: drawn, and fast (1.18 on)
        except BrowserError:
            pass

    def _make(self):
        self.tab = Ext.ask("open", {"near": self.tab}, 40)["tab"]
        self._setup()

    def _drop(self, h):
        try:
            Ext.ask("close", {"tab": h}, 10)
        except BrowserError:
            pass

    def call(self, method: str, params: dict | None = None, timeout: float = 30) -> dict:
        return Ext.ask("cdp", {"tab": self.tab, "method": method, "params": params or {}}, timeout + 5 if timeout >= 1 else timeout)

    # a click (or Enter) that opens a new tab: the agent goes on in that tab, as a person would; the one it left stays
    # open in the group and closes with it
    def click(self, ref: int):
        since = time.time() * 1000
        super().click(ref)
        self._follow(since)

    def type(self, ref: int, text: str, submit: bool):
        since = time.time() * 1000
        super().type(ref, text, submit)
        if submit:
            self._follow(since)

    def _follow(self, since: float):
        for _ in range(1):                  # Chrome names the new tab at the click: the wait for the page covers it
            try:
                r = Ext.ask("follow", {"tab": self.tab, "since": since - 50}, 10)
            except BrowserError:
                return
            if r.get("tab"):
                self._tabs()                      # the tab it leaves, on the list before the new one joins it
                self.tab, self.opened = r["tab"], True
                self._tabs()
                for m, p in (("Page.enable", {}), ("Page.setDownloadBehavior", {"behavior": "deny"}),
                             ("Emulation.setFocusEmulationEnabled", {"enabled": True})):
                    try:
                        self.call(m, p)
                    except BrowserError:
                        pass
                self.settle()
                return

    def shot(self, quality: int = 55) -> bytes | None:
        """The tab as its window last drew it, from the extension (1.17 on: before, the tab sat in the user's own window); None when that can't be had."""
        vt = tuple(int(x) for x in re.findall(r"\d+", Ext.version or "")[:2])
        if vt < (1, 17):
            return None
        # Chrome allows two of these a second across all of it: spaced out, and once more after a refusal
        for _ in range(2):
            with Ext.shot_lock:
                time.sleep(max(0.0, Ext.shot_at + 0.55 - time.time()))
                Ext.shot_at = time.time()
            try:
                return base64.b64decode(Ext.ask("shot", {"tab": self.tab, "quality": quality}, 10)["data"])
            except BrowserError as e:
                if "MAX_CAPTURE" not in str(e):
                    print(f"browser: the extension's capture failed: {e}", file=sys.stderr)
                    return None
            except (KeyError, ValueError):
                return None
        return None

    def screenshot(self, full: bool = False) -> bytes:
        if not full and (img := self.shot(70)):
            return img
        return super().screenshot(full)

    def alive(self) -> bool:
        return Ext.state()["connected"]

    def close(self):
        for h in [t["h"] for t in self._tabs()]:
            self._drop(h)


def kind_of(b) -> str:
    """"yours" (a tab in the user's Chrome, signed in as them) or "fresh" (the headless one, signed in nowhere)."""
    return "yours" if isinstance(b, ExtBrowser) or getattr(b, "mine", False) else "fresh"


def yours_ready() -> str:
    """The user's Chrome as the settings name it ("extension" or "chrome") when it can be used now, else ""."""
    use = settings()["use"]
    if use == "extension" and Ext.state()["connected"]:
        return use
    if use == "chrome":
        return use
    return ""


def get(sid: str, want: str | None = None) -> Browser:
    """The chat's browser. want: "fresh" or "yours" for an `open` that asks for one (the other kind, if open, is closed
    first); None keeps whichever is open. A new one is the headless browser unless "yours" is asked for: a tab in the
    user's Chrome sits in the background of a window they may be away from, where Chrome runs it slowly (seconds a step,
    where the headless one takes a fraction), so it is for sites that need their account."""
    with _lock:
        b = _open.get(sid)
        if b is not None and (not b.alive() or (want and kind_of(b) != want)):
            _open.pop(sid, None)
            dead, b = b, None
        else:
            dead = None
        if b is not None:
            b.used = time.time()
            _reaper()
            return b
    if dead:
        dead.close()
    # started outside the lock: a first connect waits for you to allow it in Chrome, and the other chats needn't wait too
    use = settings()["use"]
    if use == "off":
        raise BrowserError("the browser is turned off in Settings > Browser")
    if use in ("extension", "chrome") and want != "yours":
        use = "fresh"
    elif want == "yours" and not yours_ready():
        raise BrowserError("the user's own Chrome isn't connected (Settings > Browser): open it without as_me, in the "
                           "fresh browser, or ask the user to connect Chrome")
    nb = ExtBrowser() if use == "extension" else Browser(use)
    with _lock:
        b = _open.get(sid)
        if b is None:
            b = _open[sid] = nb
            nb = None
        b.used = time.time()
        _reaper()
    if nb:
        nb.close()                                          # the same chat started one meanwhile: that one is kept
    return b


_keep: set[str] = set()                    # chats whose browser stays open after their turns (keep_open), till closed
_last: dict[str, tuple[str, str]] = {}     # chat -> (url, kind) of a browser closed at the end of a turn, to reopen
# chat -> the sites on this machine or the local network it may be on: opened with `open` (the user was asked) or by
# the user in the live view. Kept per chat, not per browser window: a browser closed as a turn ended and reopened at
# its page next turn is the same chat, and a reload of that page must not count as an unapproved visit.
_ok_local: dict[str, set[str]] = {}


def close(sid: str):
    with _lock:
        b = _open.pop(sid, None)
    if b:
        b.close()


def close_all():
    for sid in list(_open):
        close(sid)


_reaping = False


def _reaper():
    global _reaping
    if _reaping:
        return
    _reaping = True

    def run():
        while True:
            time.sleep(30)
            for sid, b in list(_open.items()):
                if time.time() - b.used > IDLE:
                    close(sid)
    threading.Thread(target=run, daemon=True, name="browser-reaper").start()


atexit.register(close_all)
