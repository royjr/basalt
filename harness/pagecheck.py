"""After an edit to a web page: the page opened as the user will see it, and what its console says told to the model in
the edit's own result, so a script that throws is fixed before anyone opens the page and finds it blank.

The page is loaded from the agent's own viewer address (the same walled-off frame the Files viewer shows: no origin of
its own, so it can't call this app), in a headless Chrome of its own with a throwaway profile. It gets a moment to run,
then one click in its middle (most toys and games start on a click), and a moment more. Errors are its uncaught
exceptions, console.error calls, and resources that failed to load. Requests to this computer or the home network are
refused, save the page's own files: the page runs unattended, and it is not to reach anything the user's own browser
would not show it. One Chrome is shared, kept a few minutes after its last check, and a check has a few seconds."""
from __future__ import annotations

import ipaddress
import json
import os
import re
import threading
import time
import urllib.parse
from pathlib import Path

PAGES = (".html", ".htm")
PARTS = (".js", ".mjs", ".css")          # an edit to one of these checks the pages beside it that use it
IDLE = 180                               # seconds the shared Chrome is kept after its last check
MAX_SHOWN = 8

_lock = threading.Lock()
_b = None                                # the shared checker (Checker), or None
_last = 0.0


def pages_for(paths: list[Path]) -> list[Path]:
    """The pages to check after an edit to these files: an edited page itself; for a script or stylesheet, the pages in
    its folder that name it. At most two."""
    out: list[Path] = []
    for p in paths:
        ext = p.suffix.lower()
        if ext in PAGES and p.is_file():
            out.append(p)
        elif ext in PARTS and p.parent.is_dir():
            for q in sorted(p.parent.iterdir())[:200]:
                if q.suffix.lower() in PAGES and q.is_file() and q.stat().st_size < 2_000_000:
                    try:
                        if p.name in q.read_text("utf-8", "replace"):
                            out.append(q)
                    except OSError:
                        pass
    seen, uniq = set(), []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq[:2]


def _private(host: str) -> bool:
    h = (host or "").strip("[]").lower()
    if not h or h == "localhost" or h.endswith((".localhost", ".local", ".lan", ".home", ".internal", ".ts.net")):
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return "." not in h                      # a bare name: a machine on the home network
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified or ip in ipaddress.ip_network("100.64.0.0/10")


class Checker:
    """A headless Chrome (harness.browser.Browser starts it) read event by event: Browser.call drops the events that
    come while it waits for an answer, and the console is all events."""

    def __init__(self):
        from harness.browser import Browser
        self.b = Browser("fresh")
        self.ws = self.b.ws
        self.n = 10_000
        self.res: dict[int, dict] = {}
        self.events: list[tuple[str, dict]] = []
        self.allow = ""                          # the URL prefix the page's own files are under
        self.wlock = threading.Lock()
        self.dead = False
        self.ws.sock.settimeout(None)
        threading.Thread(target=self._read, daemon=True).start()
        self.urls: dict[str, str] = {}
        for m, p in (("Runtime.enable", {}), ("Log.enable", {}), ("Network.enable", {}),
                     ("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]})):
            self.call(m, p)

    def _send(self, method: str, params: dict | None = None) -> int:
        with self.wlock:
            self.n += 1
            self.ws.send(json.dumps({"id": self.n, "method": method, "params": params or {}}))
            return self.n

    def call(self, method: str, params: dict | None = None, timeout: float = 10) -> dict:
        i = self._send(method, params)
        end = time.monotonic() + timeout
        while i not in self.res:
            if self.dead or time.monotonic() > end:
                raise RuntimeError(f"{method}: no answer")
            time.sleep(0.01)
        r = self.res.pop(i)
        if "error" in r:
            raise RuntimeError(r["error"].get("message", "error"))
        return r.get("result", {})

    def _read(self):
        while True:
            try:
                m = json.loads(self.ws.recv())
            except Exception:
                self.dead = True
                return
            if "id" in m:
                self.res[m["id"]] = m
                continue
            method, p = m.get("method", ""), m.get("params") or {}
            try:
                if method == "Fetch.requestPaused":
                    url = p["request"]["url"]
                    u = urllib.parse.urlsplit(url)
                    ok = url.startswith(self.allow) or u.scheme in ("data", "blob") or (u.scheme in ("http", "https", "ws", "wss") and not _private(u.hostname or ""))
                    if ok:
                        self._send("Fetch.continueRequest", {"requestId": p["requestId"]})
                    else:
                        self._send("Fetch.failRequest", {"requestId": p["requestId"], "errorReason": "BlockedByClient"})
                elif method == "Page.javascriptDialogOpening":       # alert(), confirm(): answered, or the page hangs
                    self._send("Page.handleJavaScriptDialog", {"accept": True})
                elif method in ("Runtime.exceptionThrown", "Runtime.consoleAPICalled", "Log.entryAdded"):
                    self.events.append((method, p))
                elif method == "Network.requestWillBeSent":
                    self.urls[p["requestId"]] = p["request"]["url"]
                elif method == "Network.responseReceived" and (p.get("response") or {}).get("status", 0) >= 400:
                    self.events.append(("bad", {"url": p["response"]["url"], "why": f"HTTP {p['response']['status']}"}))
                elif method == "Network.loadingFailed" and not p.get("canceled"):
                    url = self.urls.get(p.get("requestId"), "")
                    blocked = p.get("blockedReason") or "BLOCKED_BY_CLIENT" in (p.get("errorText") or "")
                    if not any(e[0] == "bad" and e[1]["url"] == url for e in self.events):
                        self.events.append(("bad", {"url": url, "why": "blocked" if blocked else p.get("errorText", "failed")}))
            except Exception:
                pass

    def close(self):
        try:
            self.b.close()
        except Exception:
            pass


def _shift(page: Path) -> tuple[int, int]:
    """The viewer puts web/pagestore.js into the page just after <head>: lines past it are off by its line count."""
    try:
        html = page.read_bytes()[:4096]
        js = (Path(__file__).resolve().parent / "web" / "pagestore.js").read_bytes()
    except OSError:
        return 0, 0
    for pat in (rb"<head\b[^>]*>", rb"<html\b[^>]*>", rb"<!doctype[^>]*>"):
        m = re.search(pat, html, re.I)
        if m:
            return html[:m.end()].count(b"\n") + 1, js.count(b"\n")
    return 0, js.count(b"\n")


def _describe(events: list[tuple[str, dict]], page_url: str, page: Path, after: str) -> list[str]:
    at, extra = _shift(page)
    name = page.name

    def where(url: str, line) -> str:
        if line is None:
            return ""
        line = int(line) + 1                       # CDP counts from 0
        if url.split("?")[0] == page_url.split("?")[0]:
            if at and line > at:
                line = max(at, line - extra)
            return f" ({name} line {line})"
        return f" ({url.rsplit('/', 1)[-1].split('?')[0] or url} line {line})"

    out = []
    for method, p in events:
        if method == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails") or {}
            ex = d.get("exception") or {}
            text = (ex.get("description") or ex.get("value") or d.get("text") or "an exception").split("\n")[0]
            out.append(f"Uncaught {text}{where(d.get('url', ''), d.get('lineNumber'))}{after}")
        elif method == "Runtime.consoleAPICalled" and p.get("type") in ("error", "assert"):
            args = p.get("args") or []
            text = " ".join(str(a.get("value", a.get("description", ""))) for a in args)[:300]
            fr = ((p.get("stackTrace") or {}).get("callFrames") or [{}])[0]
            out.append(f"console.error: {text}{where(fr.get('url', ''), fr.get('lineNumber'))}{after}")
        elif method == "bad":                       # a file the page asked for that didn't come
            url = p["url"]
            if not url or "favicon" in url:
                continue
            short = url.removeprefix(page_url.rsplit("/", 1)[0] + "/") if url.startswith(page_url.rsplit("/", 1)[0] + "/") else url
            if p["why"] == "blocked":
                out.append(f"refused: {url} is on this computer or the home network (not allowed in this check){after}")
            elif short != url and not (page.parent / urllib.parse.unquote(short.split("?")[0])).exists():
                out.append(f"failed to load {short}: no such file next to the page{after}")
            else:
                out.append(f"failed to load {short}: {p['why']}{after}")
        elif method == "Log.entryAdded":           # the rest the browser itself says is wrong (not the loads: those are above)
            e = p.get("entry") or {}
            if e.get("level") != "error" or e.get("source") == "network" or "Failed to load resource" in (e.get("text") or ""):
                continue
            out.append(f"{e.get('text', '')}{after}")
    return out


def check(page: Path, url: str, allow: str) -> list[str]:
    """The console errors of the page at url (the viewer's address for page), on load and after a click."""
    global _b, _last
    with _lock:
        if _b is None or _b.dead or not _b.b.alive():
            if _b is not None:
                _b.close()
            _b = Checker()
        c = _b
        c.allow = allow
        try:
            c.events.clear()
            c.call("Page.navigate", {"url": url}, timeout=10)
            end = time.time() + 6
            while time.time() < end:
                try:
                    r = c.call("Runtime.evaluate", {"expression": "document.readyState", "returnByValue": True}, 2)
                    if r.get("result", {}).get("value") == "complete":
                        break
                except RuntimeError:
                    pass
                time.sleep(0.1)
            time.sleep(1.5)
            loaded = list(c.events)
            c.events.clear()
            for t in ("mousePressed", "mouseReleased"):
                c.call("Input.dispatchMouseEvent", {"type": t, "x": 640, "y": 450, "button": "left", "clickCount": 1})
            time.sleep(1.5)
            clicked = list(c.events)
            c.call("Page.navigate", {"url": "about:blank"})      # it stops running until the next check
        finally:
            _last = time.time()
            t = threading.Timer(IDLE + 1, _reap)
            t.daemon = True
            t.start()
    errs = _describe(loaded, url, page, "") + _describe(clicked, url, page, ", after a click in the middle")
    uniq = list(dict.fromkeys(errs))
    return uniq


def _reap():
    global _b
    with _lock:
        if _b is not None and time.time() - _last > IDLE:
            _b.close()
            _b = None


def note(found: dict[str, list[str]]) -> tuple[str, int]:
    """found: a page's name → its errors. The text for the edit's result, and how many."""
    if not found:
        return "", 0
    parts, n = [], 0
    for name, errs in found.items():
        if errs:
            n += len(errs)
            shown = errs[:MAX_SHOWN] + ([f"... and {len(errs) - MAX_SHOWN} more"] if len(errs) > MAX_SHOWN else [])
            parts.append(f"{name} opened in a browser (as the user will see it) logged errors in its console (fix them):\n"
                         + "\n".join(shown))
        else:
            parts.append(f"{name} opened in a browser with a clean console (on load and after a click in the middle).")
    return "\n\n".join(parts), n
