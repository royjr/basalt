"""Browser: a real (headless) Chrome the agent drives, for pages WebFetch can't read (built by JavaScript, behind a click)
and for checking a web app it is working on. harness/browser.py runs the browser."""
from __future__ import annotations

import base64

from harness.tools.base import Context, Result, Tool, ToolError, cut, schema

ACTIONS = ("open", "snapshot", "click", "type", "select", "scroll", "back", "screenshot", "close")


class Browser(Tool):
    name = "Browser"
    kind = "exec"                # it reaches the web and can submit forms: as a command, it asks in Ask first
    description = """
A real web browser that keeps its page between calls: a headless Chrome with a fresh profile and no logins, or, if the
user chose it in Settings, a tab of your own in the user's Chrome, signed in to their sites as them (the first result
says which). Use it when
WebFetch isn't enough: pages built by JavaScript, content behind clicks or forms, or to check a web app you are working
on (http://localhost:PORT). For a plain page or document, WebFetch is quicker.

Actions:
- open {url}: go to a page; returns its outline.
- snapshot: the current page's outline: title, address, its text, and every link, button and field numbered [n].
- click {ref}: click element [n] from the latest outline; returns the new outline.
- type {ref, text, submit?}: replace the text in field [n] (submit: press Enter after).
- select {ref, option}: choose an option (by its text) in list [n].
- scroll {direction: down|up}, back: as in a browser.
- screenshot {full?}: what the page looks like (the visible part, or the whole page): for layout, images, charts.
- close: shut the browser (it also closes itself after 10 idle minutes).
Numbers change when the page does: act on the latest outline. Don't sign in or enter personal data unless the user asks.
Signed in as the user, you act as them: read freely, but post, send, buy, delete or change an account's settings only
when the user asked for exactly that."""
    schema = schema({
        "action": {"type": "string", "enum": list(ACTIONS)},
        "url": {"type": "string", "description": "open: the address"},
        "ref": {"type": "integer", "description": "click, type, select: the element's number from the latest outline"},
        "text": {"type": "string", "description": "type: the text"},
        "submit": {"type": "boolean", "description": "type: press Enter after typing"},
        "option": {"type": "string", "description": "select: the option's text"},
        "direction": {"type": "string", "enum": ["down", "up"]},
        "full": {"type": "boolean", "description": "screenshot: the whole page, not only the visible part"},
    }, ["action"])

    def summary(self, inp: dict) -> str:
        a = inp.get("action", "")
        if a == "open":
            return inp.get("url", "")
        if a in ("click", "type", "select"):
            return f"{a} [{inp.get('ref', '?')}]" + (f" {inp.get('text', '')!r}" if a == "type" else f" {inp.get('option', '')!r}" if a == "select" else "")
        return a

    def run(self, ctx: Context, inp: dict) -> Result:
        from harness import browser as br
        a = inp.get("action")
        if a not in ACTIONS:
            raise ToolError(f"action is one of: {', '.join(ACTIONS)}")
        sid = ctx.session.id
        if a == "close":
            br.close(sid)
            return Result("Closed the browser.", display={"browser": "closed"})
        try:
            fresh = sid not in br._open
            b = br.get(sid)
            if a == "open":
                url = (inp.get("url") or "").strip()
                if not url:
                    raise ToolError("open needs a url")
                if "://" not in url:
                    url = ("http://" if url.startswith(("localhost", "127.")) else "https://") + url
                if not url.startswith(("http://", "https://")):
                    raise ToolError("only http and https pages")
                b.open(url)
            elif a in ("click", "type", "select"):
                if not isinstance(inp.get("ref"), int):
                    raise ToolError(f"{a} needs ref: an element's number from the latest outline")
                if a == "click":
                    b.click(inp["ref"])
                elif a == "type":
                    b.type(inp["ref"], inp.get("text") or "", bool(inp.get("submit")))
                else:
                    b.select(inp["ref"], inp.get("option") or "")
            elif a == "scroll":
                b.scroll(inp.get("direction", "down") != "up")
            elif a == "back":
                b.back()
            if a == "screenshot":
                img = b.screenshot(bool(inp.get("full")))
                o = b.outline()
                return Result([{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                            "data": base64.b64encode(img).decode()}},
                               {"type": "text", "text": f"Screenshot of {o['title'] or o['url']} ({o['url']}), {len(img) // 1024} kB. "
                                                       "The user sees it in the chat, under this step: no need to save or show it again."}],
                              display={"browser": o["url"], "title": o["title"]})
            o = b.outline()
        except br.BrowserError as e:
            raise ToolError(str(e))
        where = f"{'more below' if o['scroll'] + o['view'] < o['height'] - 4 else 'the end of the page'}"
        text = (f"{o['title']}\n{o['url']}\n\n{o['text']}" + (" …(cut)" if o["cut"] else "") +
                f"\n\n({where}; scrolled {o['scroll']}px of {o['height']}px)\n\nActions:\n" + ("\n".join(o["actions"]) or "(none)"))
        if fresh:
            text = ("(Browser: a tab of your own in the user's Chrome, signed in to their sites as them.)\n\n"
                    if b.mine else "(Browser started with a fresh profile: signed in nowhere.)\n\n") + text
        return Result(cut(text, 40000), display={"browser": o["url"], "title": o["title"]})
