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


def frame(store, sid: str):
    """(jpeg bytes, headers) or (None, why)."""
    from harness import browser as br
    _, b = find(store, sid)
    if b is None:
        return None, "no browser open"
    try:
        r = b.call("Page.captureScreenshot", {"format": "jpeg", "quality": 60}, 10)
        at = b.js("[location.href, document.title]", 5) or ["", ""]
    except br.BrowserError as e:
        return None, str(e)
    import base64
    if getattr(b, "held", False):
        b.used = time.time()            # watched and in use: not closed as idle
    return base64.b64decode(r["data"]), {"X-Url": _h(at[0]), "X-Title": _h(at[1]), "X-Held": "1" if getattr(b, "held", False) else "0"}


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
            w, h = b.js("[innerWidth, innerHeight]", 5)
            b.click_at(float(body["x"]) * w, float(body["y"]) * h)
        elif a == "key":
            b.key(str(body.get("keys") or ""))
        elif a == "text":
            b._input("Input.insertText", {"text": str(body.get("text") or "")})
        elif a == "scroll":
            w, h = b.js("[innerWidth, innerHeight]", 5)
            b._input("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": w / 2, "y": h / 2, "deltaX": 0,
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
        else:
            return {"ok": False, "error": "unknown act"}
    except (br.BrowserError, KeyError, TypeError, ValueError) as e:
        return {"ok": False, "error": str(e)}
    b.used = time.time()
    return {"ok": True, "held": bool(getattr(b, "held", False))}


def wait_for_user(b, cancel) -> bool:
    """A Browser step while the user holds the page: wait for them to hand it back. True when they did."""
    end = time.time() + WAIT
    while getattr(b, "held", False) and time.time() < end:
        if cancel is not None and cancel.is_set():
            return False
        time.sleep(0.5)
    return not getattr(b, "held", False)
