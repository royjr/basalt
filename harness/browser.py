"""A headless Chrome for the agent's Browser tool, driven over the DevTools protocol (a WebSocket; spoken here with the
standard library, so nothing to install). One browser per chat, started on first use with a fresh profile of its own
(none of your cookies or logins), closed after a few idle minutes, when the chat is deleted, or when the agent stops.

Or, when you turn it on in the agent's Settings (Browser), from a copy of one of your Chrome profiles, taken fresh each
time a browser starts: your sign-ins (cookies, site storage) come along; saved passwords, cards, autofill, history and
extensions do not. What the agent does there stays in the copy, which goes when its browser closes. A copy, because
Chrome won't share a profile it has open, and won't be driven on your real one.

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
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from harness.store import HOME

IDLE = 600                      # seconds unused before a chat's browser closes
CHROME_DIR = Path.home() / ".config" / "google-chrome"
SETTINGS = HOME / "browser.json"            # {"profile": "" (a fresh one) or the Chrome profile folder ("Default", …)}
# what a profile copy takes: the sign-ins and the sites' own storage; never Login Data (passwords), Web Data (cards,
# addresses), History, or Extensions
TAKE = ("Cookies", "Preferences", "Local Storage", "Session Storage", "IndexedDB", "WebStorage")


def settings() -> dict:
    try:
        d = json.loads(SETTINGS.read_text())
    except (OSError, ValueError):
        d = {}
    return {"profile": d.get("profile") or ""}


def save_settings(profile: str):
    if profile and profile not in {p["dir"] for p in profiles()}:
        raise ValueError(f"no Chrome profile {profile!r}")
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps({"profile": profile}))
    close_all()                                     # browsers open now started from the old choice


def profiles() -> list[dict]:
    """Your Chrome profiles: folder, the name Chrome shows, and the account signed in to Chrome, if any."""
    try:
        cache = json.loads((CHROME_DIR / "Local State").read_text())["profile"]["info_cache"]
    except (OSError, ValueError, KeyError):
        return []
    return [{"dir": k, "name": v.get("name") or k, "account": v.get("user_name") or ""}
            for k, v in sorted(cache.items()) if (CHROME_DIR / k / "Cookies").exists()]


def _copy_profile(src: str, dst: str):
    os.makedirs(os.path.join(dst, "Default"), exist_ok=True)
    shutil.copy2(CHROME_DIR / "Local State", dst)
    for name in TAKE:
        f = CHROME_DIR / src / name
        try:
            if f.is_dir():
                shutil.copytree(f, os.path.join(dst, "Default", name), symlinks=True,
                                ignore=shutil.ignore_patterns("LOCK", "*.lock"))
            elif f.is_file():
                shutil.copy2(f, os.path.join(dst, "Default", name))
        except (OSError, shutil.Error):
            pass                                    # a file Chrome changed mid-copy: the rest still counts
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
  for (const e of document.querySelectorAll(act)) {
    if (!visible(e) || seen.has(e)) continue;
    seen.add(e); n++; e.setAttribute('data-bref', n);
    const tag = e.tagName.toLowerCase(), type = e.type ? ` ${e.type}` : '';
    let what = tag === 'a' ? 'link' : tag === 'input' ? `input${type}` : tag === 'textarea' ? 'textbox' : tag === 'select' ? 'select' : e.getAttribute('role') || tag;
    let extra = '';
    if (tag === 'a') { try { extra = ' -> ' + new URL(e.href).pathname.slice(0, 60); } catch (_) {} }
    if (tag === 'input' || tag === 'textarea') extra = e.value ? ` = "${String(e.value).slice(0, 40)}"` : '';
    if (tag === 'select') extra = ` = "${(e.selectedOptions[0] || {}).text || ''}"`;
    if (e.checked) extra += ' (checked)';
    if (e.disabled) extra += ' (disabled)';
    out.push(`[${n}] ${what} "${label(e)}"${extra}`);
    if (out.length >= 300) break;
  }
  text = (document.body ? document.body.innerText : '').replace(/\n{3,}/g, '\n\n').trim();
  return JSON.stringify({ title: document.title, url: location.href, text: text.slice(0, max), cut: text.length > max,
    actions: out, scroll: Math.round(scrollY), height: document.documentElement.scrollHeight, view: innerHeight });
})()
"""


class Browser:
    def __init__(self, mine: str = ""):
        # your profile's sign-ins open only in Google Chrome (their key in the keyring is Chrome's)
        exe = next((shutil.which(c) for c in (CHROMES[:2] if mine else CHROMES) if shutil.which(c)), None)
        if not exe:
            raise BrowserError("no Google Chrome on this machine" if mine else "no Chrome or Chromium on this machine")
        self.mine = mine
        self.profile = tempfile.mkdtemp(prefix="basalt-browser-")
        if mine:
            _copy_profile(mine, self.profile)
        self.proc = subprocess.Popen(
            [exe, "--headless=new", "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
             f"--user-data-dir={self.profile}", "--profile-directory=Default", "--no-first-run", "--no-default-browser-check", "--disable-gpu",
             "--disable-extensions", "--disable-background-networking", "--disable-sync", "--mute-audio",
             "--window-size=1280,900", "about:blank"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True)
        port = None
        t0 = time.time()
        while time.time() - t0 < 20:
            line = self.proc.stderr.readline()
            if not line and self.proc.poll() is not None:
                break
            m = re.search(r"DevTools listening on ws://127\.0\.0\.1:(\d+)/", line)
            if m:
                port = int(m.group(1))
                break
        if not port:
            self.close()
            raise BrowserError("Chrome did not start")
        threading.Thread(target=self._drain, daemon=True).start()
        self.port = port
        pages = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10).read())
        page = next(p for p in pages if p.get("type") == "page")
        self.ws = _WS(page["webSocketDebuggerUrl"])
        self.lock = threading.Lock()
        self.n = 0
        self.used = time.time()
        self.call("Page.enable")
        try:
            self.call("Page.setDownloadBehavior", {"behavior": "deny"})    # nothing saved to this machine from a page
        except BrowserError:
            pass
        self.call("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        if mine:
            # the sites know you from your Chrome: they see the same browser name, not "HeadlessChrome"
            try:
                ua = self.call("Browser.getVersion").get("userAgent", "")
                if "HeadlessChrome" in ua:
                    self.call("Network.setUserAgentOverride", {"userAgent": ua.replace("HeadlessChrome", "Chrome")})
            except BrowserError:
                pass

    def _drain(self):
        try:
            for _ in self.proc.stderr:
                pass
        except (OSError, ValueError):
            pass

    def call(self, method: str, params: dict | None = None, timeout: float = 30) -> dict:
        with self.lock:
            self.n += 1
            mid = self.n
            self.ws.sock.settimeout(timeout)
            self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            while True:
                try:
                    msg = json.loads(self.ws.recv())
                except socket.timeout:
                    raise BrowserError(f"the page did not answer in {timeout:.0f}s")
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
        """Wait for the page to load and go quiet a moment (a click may start a navigation, or only redraw)."""
        time.sleep(0.3)
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                if self.js("document.readyState", 5) == "complete":
                    break
            except BrowserError:
                pass
            time.sleep(0.25)
        time.sleep(0.4)

    # ---- what the tool does ----
    def open(self, url: str):
        r = self.call("Page.navigate", {"url": url}, 45)
        if r.get("errorText"):
            raise BrowserError(f"could not open {url}: {r['errorText']}")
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

    def click(self, ref: int):
        x, y = self._point(ref)
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            self.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})
        self.settle()

    def type(self, ref: int, text: str, submit: bool):
        self._point(ref)
        self.js(f"""(() => {{ const e = document.querySelector('[data-bref="{int(ref)}"]'); e.focus();
            if ('value' in e && e.tagName !== 'SELECT') {{ e.value = ''; e.dispatchEvent(new Event('input', {{bubbles: true}})); }} }})()""")
        if text:
            self.call("Input.insertText", {"text": text})
        if submit:
            for kind in ("keyDown", "keyUp"):
                self.call("Input.dispatchKeyEvent", {"type": kind, "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13,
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


def get(sid: str) -> Browser:
    with _lock:
        b = _open.get(sid)
        if b is not None and b.proc.poll() is not None:
            b.close()
            b = None
        if b is None:
            b = _open[sid] = Browser(settings()["profile"])
        b.used = time.time()
        _reaper()
        return b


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
