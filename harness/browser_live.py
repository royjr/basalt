"""Watching the agent's browser live, and taking it over (the chat's Browser panel; harness/web/app.js liveBrowser).

GET  /api/sessions/ID/browser        {open, held}: whether the chat has a browser open (cheap, no screenshot)
GET  /api/sessions/ID/browser/frame  the page as it is now: a JPEG, with its address, title and who holds it in headers
POST /api/sessions/ID/browser        {act: "hold"} the user takes it over; {act: "release"} hands it back;
                                     {act: "click", x, y} (fractions of the frame), {act: "key", keys}, {act: "text", text},
                                     {act: "scroll", dy}, {act: "back"}, {act: "open", url}

While the user holds it the agent's Browser steps wait for them (tools/browser.py: wait_for_user), so the two never act
on the page at once. The chat's own browser, else the one a subagent of the chat has open."""
from __future__ import annotations

import time

WAIT = 15 * 60          # longest a Browser step waits for the user to hand the page back


def find(store, sid: str):
    """The browser this chat watches: its own, else its newest subagent's that is open."""
    from harness import browser as br
    if sid in br._open:
        return sid, br._open[sid]
    kids = [k for k, s in list(store.sessions.items()) if s.meta.get("parent") == sid and k in br._open]
    kids.sort(key=lambda k: -br._open[k].used)
    return (kids[0], br._open[kids[0]]) if kids else (None, None)


def status(store, sid: str) -> dict:
    """Cheap: whether this chat has a browser open (no screenshot), and who holds it."""
    _, b = find(store, sid)
    return {"open": b is not None, "held": bool(b is not None and getattr(b, "held", False))}


def _meta(b) -> dict:
    """The page's address, title and size, read at most every 1.5 s (one round trip fewer per frame)."""
    m = getattr(b, "_live_meta", None)
    if m is None or time.time() - m["at"] > 1.5:
        url, title, w, h = b.js("[location.href, document.title, innerWidth, innerHeight]", 5) or ["", "", 0, 0]
        m = b._live_meta = {"at": time.time(), "url": url, "title": title, "w": w or 1280, "h": h or 900}
    return m


def frame(store, sid: str, width: int = 0):
    """(jpeg bytes, headers) or (None, why). width: the panel's, in device pixels: the page is scaled down to it."""
    from harness import browser as br
    _, b = find(store, sid)
    if b is None:
        return None, "no browser open"
    try:
        m = _meta(b)
        p = {"format": "jpeg", "quality": 55}
        if width and width < m["w"]:
            p["clip"] = {"x": 0, "y": 0, "width": m["w"], "height": m["h"], "scale": max(0.2, width / m["w"])}
        r = b.call("Page.captureScreenshot", p, 10)
    except br.BrowserError as e:
        return None, str(e)
    import base64
    if getattr(b, "held", False):
        b.used = time.time()            # watched and in use: not closed as idle
    return base64.b64decode(r["data"]), {"X-Url": _h(m["url"]), "X-Title": _h(m["title"]), "X-Held": "1" if getattr(b, "held", False) else "0"}


def _h(s: str) -> str:
    from urllib.parse import quote
    return quote(str(s or "")[:500], safe=" /:?&=#.,-_~()")


def act(store, sid: str, body: dict) -> dict:
    from harness import browser as br
    _, b = find(store, sid)
    if b is None:
        return {"ok": False, "error": "no browser open"}
    a = body.get("act")
    try:
        if a == "hold":
            b.held = True
        elif a == "release":
            b.held = False
        elif a == "click":
            m = _meta(b)
            x, y = float(body["x"]) * m["w"], float(body["y"]) * m["h"]
            for kind in ("mouseMoved", "mousePressed", "mouseReleased"):   # straight to the page: no wait, no drawn cursor
                b._input("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})
        elif a == "key":
            _keys(b, str(body.get("keys") or ""))
        elif a == "text":
            b._input("Input.insertText", {"text": str(body.get("text") or "")})
        elif a == "scroll":
            m = _meta(b)
            b._input("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": m["w"] / 2, "y": m["h"] / 2, "deltaX": 0,
                                                  "deltaY": float(body.get("dy") or 0)})
        elif a == "back":
            b.back()
        elif a == "open":
            url = str(body.get("url") or "").strip()
            if "://" not in url:
                url = "https://" + url
            if not url.startswith(("http://", "https://")):
                return {"ok": False, "error": "only http and https pages"}
            b.open(url)
            from harness.tools.browser import _origin       # the user opened it themselves: the agent may stay on it
            b.__dict__.setdefault("ok_local", set()).add(_origin(url))
        else:
            return {"ok": False, "error": "unknown act"}
    except (br.BrowserError, KeyError, TypeError, ValueError) as e:
        return {"ok": False, "error": str(e)}
    b.used = time.time()
    return {"ok": True, "held": bool(getattr(b, "held", False))}


def _keys(b, keys: str):
    """Browser.key without its wait for the page: the user sees the result in the next frame."""
    from harness.browser import KEYS
    for combo in keys.split():
        *mods, k = combo.split("+")
        bits = sum({"alt": 1, "ctrl": 2, "control": 2, "meta": 4, "cmd": 4, "shift": 8}.get(x.lower(), 0) for x in mods)
        name = KEYS.get(k.lower(), (k, k, ord(k.upper()) if len(k) == 1 else 0))
        for kind in ("keyDown", "keyUp"):
            p = {"type": kind, "key": name[0], "code": name[1], "windowsVirtualKeyCode": name[2], "modifiers": bits}
            if kind == "keyDown" and len(name[0]) == 1 and not bits & 6:
                p["text"] = name[0]
            elif kind == "keyDown" and name[0] == "Enter":
                p["text"] = "\r"
            b._input("Input.dispatchKeyEvent", p)


def wait_for_user(b, cancel) -> bool:
    """A Browser step while the user holds the page: wait for them to hand it back. True when they did."""
    end = time.time() + WAIT
    while getattr(b, "held", False) and time.time() < end:
        if cancel is not None and cancel.is_set():
            return False
        time.sleep(0.5)
    return not getattr(b, "held", False)
