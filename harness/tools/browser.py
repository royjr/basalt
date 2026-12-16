"""Browser: a real (headless) Chrome the agent drives, for pages WebFetch can't read (built by JavaScript, behind a click)
and for checking a web app it is working on. harness/browser.py runs the browser."""
from __future__ import annotations

import base64
import json
import time

from harness.tools.base import Context, Result, Tool, ToolError, cut, schema

ACTIONS = ("open", "lens", "snapshot", "find", "click", "hover", "type", "key", "select", "scroll", "back", "wait", "js",
           "screenshot", "my_tabs", "switch_tab", "close_tab", "close")
CHROME = ("tabs", "read", "history", "bookmarks", "downloads")   # the user's own Chrome, through the extension only


class Browser(Tool):
    name = "Browser"
    kind = "exec"                # it reaches the web and can submit forms: as a command, it asks in Ask first
    description = """
A real web browser that keeps its page between calls: a fast headless Chrome with a fresh profile and no logins. For a
site that needs the user's account (their mail, orders, a page only they can see), open it with as_me: true: a tab of
your own in the user's Chrome, signed in as them, when they connected it in Settings: search and read the public web
without it; open without as_me to go back to the fast one. The first result says which you have. Use it when
WebFetch isn't enough: pages built by JavaScript, content behind clicks or forms, or to check a web app you are working
on (http://localhost:PORT). For a plain page or document, WebFetch is quicker.

Actions:
- open {url, as_me?, new_tab?}: go to a page; returns its outline. as_me: in the user's own Chrome (see above).
  new_tab: in a new tab of your own, keeping the page you're on in its tab (to compare pages, or come back to one).
- my_tabs: your own tabs, numbered, and which one you're in. switch_tab {tab}: go on in that tab; close_tab {tab}: close
  one (not the last). Every step acts in the tab you're in. A link that opens a new tab puts you in it; the tab you left
  stays on the list. Say how many tabs you have from my_tabs, never from memory.
- lens {path}: search by image: the picture at path (an upload, a screenshot, a file of the chat) goes to Google Lens in
  the user's Chrome, signed in as them, and you get Lens's results page (what it is, matching pages, similar images).
  For "what is this", "where is this from", "find this product". The picture goes to Google only: never put a user's
  file on a public file host to get a link for a search (that asks the user first, and it is not needed).
- snapshot: the current page's outline: title, address, its text, and its links, buttons and fields numbered [n]
  (what is on screen first; a long page lists the rest as "more off screen").
- find {text}: the numbered elements anywhere on the page whose label or address has these words: for a link far down
  a long page, find it, then click its number. Quicker than scrolling or reading the page's source.
- click {ref}: click element [n] from the latest outline; returns the new outline. Or click {x, y}: a point in the
  latest screenshot's pixels, for what the outline doesn't number (a canvas, a map, an odd widget).
- hover {ref}: move the mouse over [n] (menus that open on hover).
- key {text}: press keys, space-separated: "Enter", "Escape", "Tab", "ArrowDown", "PageDown", "ctrl+a", "shift+Tab".
- type {ref, text, submit?}: replace the text in field [n] (submit: press Enter after).
- select {ref, option}: choose an option (by its text) in list [n].
- scroll {direction: down|up}, back: as in a browser.
- wait {seconds}: let the page work (a "checking your browser" page, a slow search), up to 10 s; returns the outline.
  Use it, not a sleep in Bash.
- js {text}: run JavaScript in the page and get its value (an expression, or an async function's result): to read
  something the outline doesn't show. Don't use it to get round what the page asks of a person.
- screenshot {full?}: what the page looks like (the visible part, or the whole page): for layout, images, charts.
- close: shut the browser (it also closes itself after 10 idle minutes).
- steps {steps}: several actions in one call, run in order, stopping at the first that fails: a list of the actions
  above as objects, like [{"action": "open", "url": "..."}, {"action": "type", "ref": 3, "text": "...", "submit": true},
  {"action": "screenshot"}]. Returns one line for each step and the last step's full result. Much quicker than a call
  each: use it whenever you know the next few steps (open, then type, then click; or several keys). A ref in a later step
  must be a number you already saw, since numbers can change when the page does.
Only when the browser is the user's Chrome through the Basalt Agent extension (the first result says "the user's Chrome"):
- tabs: the user's own open tabs (number, title, address): theirs, not yours (yours: my_tabs). You can list and read
  them, never click, type or go elsewhere in them.
- read {tab?}: the text, links and any selected text of one of the user's own tabs (a number from tabs; default: the
  tab they are looking at), read only. Use it for "this page", "the page I have open".
- history {text?, days?}: pages the user visited that match (default: the last 30 days).
- bookmarks {text?}: the user's bookmarks that match (or the latest ones).
- downloads {url?, filename?}: with url, download that file into the user's Downloads folder and say where it went;
  without, the latest downloads (text filters them).
A page that wants proof you're human (a captcha, "checking your browser", "verify you are a person"): never try to solve
it. First get round it yourself: wait a few seconds (some pass on their own), search for the same thing elsewhere, or
use WebFetch or another site. Only when none of that works and the task needs that page, as a last resort, ask the user
with AskUserQuestion to take over: say which site and why it's needed, and that they tap Browser at the top of the chat,
then Take over, get past the check, and Hand back; options like "Done" and "Skip it". Then carry on from the page.
Chrome's own bubbles and dialogs (a site asking to use the location, camera or notifications) aren't in the page: when
the user wants one answered, use the Desktop tool (screenshot, then click it) on a page opened with as_me: true.
Numbers change when the page does: act on the latest outline. Don't sign in or enter personal data unless the user asks.
Signed in as the user, you act as them: read freely, but post, send, buy, delete or change an account's settings only
when the user asked for exactly that."""
    schema = schema({
        "action": {"type": "string", "enum": list(ACTIONS + CHROME) + ["steps"]},
        "steps": {"type": "array", "items": {"type": "object"}, "description": "steps: the actions to run in order, each an object with its own action and arguments"},
        "url": {"type": "string", "description": "open: the address, or a file of this chat by its path (no server needed)"},
        "path": {"type": "string", "description": "lens: the picture to search with"},
        "as_me": {"type": "boolean", "description": "open: in a tab of the user's own Chrome, signed in as them; only for a site that needs their account"},
        "keep_open": {"type": "boolean", "description": "Leave the browser open when your turn ends (it closes then by default), from now on in this chat: when the user asks to keep it (or the page) open, or wants to use the page themselves. Pass it with any action, even a snapshot. It still closes after 10 idle minutes, or with close"},
        "ref": {"type": "integer", "description": "click, hover, type, select: the element's number from the latest outline"},
        "x": {"type": "number", "description": "click: across, in the latest screenshot's pixels"},
        "y": {"type": "number", "description": "click: down, in the latest screenshot's pixels"},
        "seconds": {"type": "number", "description": "wait: how long, up to 10"},
        "text": {"type": "string", "description": "type: the text; find: words to look for; key: the keys; js: the script; history, bookmarks, downloads: words to match"},
        "submit": {"type": "boolean", "description": "type: press Enter after typing"},
        "option": {"type": "string", "description": "select: the option's text"},
        "direction": {"type": "string", "enum": ["down", "up"]},
        "full": {"type": "boolean", "description": "screenshot: the whole page, not only the visible part"},
        "days": {"type": "integer", "description": "history: how far back, in days"},
        "filename": {"type": "string", "description": "downloads: a name for the file, inside Downloads"},
        "limit": {"type": "integer", "description": "tabs, history, bookmarks, downloads: at most this many (25)"},
        "tab": {"type": "integer", "description": "read: the user's tab's number from tabs; switch_tab, close_tab: your tab's number from my_tabs"},
        "new_tab": {"type": "boolean", "description": "open: in a new tab of your own, keeping the current one"},
    }, ["action"])

    def _chrome(self, a: str, inp: dict) -> Result:
        """The user's tabs, history, bookmarks and downloads, from their Chrome by the extension (chromeJob in
        chrome-extension/background.js)."""
        from harness import browser as br
        if br.settings()["use"] != "extension":
            raise ToolError(f"{a} needs the user's Chrome through the Basalt Agent extension (Settings > Browser > Your Chrome)")
        args = {"what": a, "text": inp.get("text") or "", "limit": inp.get("limit") or 25, "days": inp.get("days") or 30,
                "tab": inp.get("tab") or 0}
        if a == "downloads" and inp.get("url"):
            if not str(inp["url"]).startswith(("http://", "https://")):
                raise ToolError("downloads: only http and https addresses")
            args.update(url=inp["url"], filename=inp.get("filename") or "")
        try:
            r = br.Ext.ask("chrome", args, 75)
        except br.BrowserError as e:
            raise ToolError(str(e))
        if "page" in r:
            p = r["page"]
            text = f"{p.get('title')}\n{p.get('url')}\n\n" + (f"Selected:\n{p['sel']}\n\n" if p.get("sel") else "") + \
                (p.get("text") or "") + "\n\nLinks:\n" + "\n".join(p.get("links") or [])
            return Result(cut(text, 40000), display={"browser": p.get("url"), "title": p.get("title")})
        if "item" in r:
            d = r["item"]
            if d.get("state") == "complete":
                return Result(f"Downloaded to {d.get('file')} ({d.get('bytes') or 0} bytes).")
            if d.get("state") == "in_progress":
                return Result("Still downloading after a minute: it carries on in Chrome; check with downloads.")
            raise ToolError(f"the download failed: {d.get('error') or d.get('state')}")
        items = r.get("items") or []
        if not items:
            return Result(f"No {a} found." if a != "tabs" else "No other tabs open.")
        line = lambda x: (f"[{x['tab']}] " if x.get("tab") else "") + " · ".join(str(v) for v in (x.get("title"), x.get("url") or x.get("file"), x.get("last") or x.get("state") or "") if v)
        return Result(cut("\n".join(f"- {line(x)}" for x in items), 20000))

    def summary(self, inp: dict) -> str:
        a = inp.get("action", "")
        if a == "steps":
            st = [x for x in inp.get("steps") or [] if isinstance(x, dict)]
            return " → ".join(self.summary(x) for x in st[:6]) + (f" → … ({len(st)} steps)" if len(st) > 6 else "")
        if a == "open":
            return inp.get("url", "")
        if a in CHROME:
            return " ".join(x for x in (a, inp.get("text") or inp.get("url") or "") if x)
        if a == "click" and not isinstance(inp.get("ref"), int) and "x" in inp:
            return f"click at {inp.get('x')}, {inp.get('y')}"
        if a in ("find", "key", "js"):
            return f"{a} {(inp.get('text') or '')[:60]!r}"
        if a == "wait":
            return f"wait {inp.get('seconds') or 2}s"
        if a == "hover":
            return f"hover [{inp.get('ref', '?')}]"
        if a in ("click", "type", "select"):
            return f"{a} [{inp.get('ref', '?')}]" + (f" {inp.get('text', '')!r}" if a == "type" else f" {inp.get('option', '')!r}" if a == "select" else "")
        return a

    MAX_STEPS = 20

    def _steps(self, ctx: Context, inp: dict) -> Result:
        """A batch: each step run as its own call would be, in order; the first error stops it. Earlier steps come back as
        a line each (and any screenshot they took), the last in full."""
        from harness.tools.base import check_input
        steps = inp.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ToolError('steps needs a list of actions, like [{"action": "open", "url": "..."}, {"action": "screenshot"}]')
        extra = ""
        if len(steps) > self.MAX_STEPS:              # the first MAX run; the rest are named, to send in a next call
            extra = (f"\n\n(Only the first {self.MAX_STEPS} of your {len(steps)} steps ran: {self.MAX_STEPS} is the most in "
                     f"one call. Send the other {len(steps) - self.MAX_STEPS} in a next call.)")
            steps = steps[:self.MAX_STEPS]
        lines, images, last, disp = [], [], None, {}
        for i, st in enumerate(steps, 1):
            label = f"{i}. {self.summary(st) if isinstance(st, dict) else '?'}"
            try:
                if not isinstance(st, dict) or st.get("action") in ("steps", None):
                    raise ToolError("each step is an object with its own action (not another steps)")
                if ctx.cancelled.is_set():
                    raise ToolError("stopped by the user")
                r = self.run(ctx, check_input(self, st))
            except ToolError as e:
                lines.append(f"{label}: failed: {e}")
                if i < len(steps):
                    lines.append(f"Stopped there: steps {i + 1} to {len(steps)} did not run.")
                return Result("\n".join(lines), is_error=True, display={**disp, "steps": len(steps), "failed": i})
            if r.is_error:
                lines.append(f"{label}: failed: {r.content if isinstance(r.content, str) else ''}"[:600])
                if i < len(steps):
                    lines.append(f"Stopped there: steps {i + 1} to {len(steps)} did not run.")
                return Result("\n".join(lines), is_error=True, display={**disp, "steps": len(steps), "failed": i})
            disp.update({k: v for k, v in (r.display or {}).items() if k in ("browser", "title", "image", "user_chrome")})
            if isinstance(r.content, list) and i < len(steps):
                images += [b for b in r.content if b.get("type") == "image"]
            said = r.content if isinstance(r.content, str) else ""
            if i < len(steps) and st.get("action") in ("find", "js") and said:   # an answer, not a page: kept
                lines.append(f"{label}:\n{cut(said, 3000)}")
            else:
                lines.append(f"{label}: done")
            last = r
        head = "\n".join(lines) + extra + f"\n\nAfter step {len(steps)}:\n"
        if isinstance(last.content, list):
            content = images + [{"type": "text", "text": head}] + list(last.content)
        else:
            content = (images + [{"type": "text", "text": head + str(last.content)}]) if images else head + str(last.content)
        return Result(content, display={**disp, **(last.display or {}), "steps": len(steps)})

    def run(self, ctx: Context, inp: dict) -> Result:
        from harness import browser as br
        a = inp.get("action")
        if a == "steps":                          # the live view holds its captures for the whole run, not each step
            held = br._open.get(ctx.session.id)
            if held is not None:
                held.acting = getattr(held, "acting", 0) + 1
            try:
                return self._steps(ctx, inp)
            finally:
                if held is not None and getattr(held, "acting", 0):
                    held.acting -= 1
        if a in CHROME:
            return self._chrome(a, inp)
        if a not in ACTIONS:
            raise ToolError(f"action is one of: {', '.join(ACTIONS + CHROME)}")
        sid = ctx.session.id
        if a == "close":
            br._keep.discard(sid)
            br.close(sid)
            return Result("Closed the browser.", display={"browser": "closed"})
        b = None
        try:
            fresh = sid not in br._open
            want = ("yours" if inp.get("as_me") or a == "lens" else "fresh") if a in ("open", "lens") else None
            if want and sid in br._open and br.kind_of(br._open[sid]) != want:
                fresh = True                            # switching: the other kind of browser, said in its first result
            back = br._last.pop(sid, None) if sid not in br._open and a not in ("open", "lens", "close") else None
            if back:                                  # closed as the last turn ended: its page again, then the step
                b = br.get(sid, back[1])
                b.open(back[0])
                fresh = False
            else:
                b = br.get(sid, want)
            if inp.get("keep_open"):              # for this chat from now on, not only this browser, till a close
                b.keep = True
                br._keep.add(sid)
            b.acting = getattr(b, "acting", 0) + 1   # the live view holds its captures meanwhile (harness/browser_live.py)
            a_note = ""
            if getattr(b, "held", False):         # the user took the page over: looking is fine, acting waits for them
                if a in ("screenshot", "snapshot", "find", "my_tabs"):
                    a_note = "(The user has control of the browser now (they took it over): you can look, not act.)\n\n"
                else:
                    return Result("The user has taken over the browser and has control of it now: nothing was done. "
                                  "You can still look (screenshot, snapshot, find). To click, type or go elsewhere, "
                                  "tell them what you'd do and ask them to press Hand back, then try again.")
            elif getattr(b, "was_held", False):
                b.was_held = False
                a_note = "(The user had taken over the browser and has handed it back: the page may have changed.)\n\n"
            if back:
                a_note += (f"(The browser closed when your last turn ended, as it does unless keep_open is set; it was "
                           f"reopened at {back[0]}.)\n\n")
            if a not in ("open", "close"):            # where an earlier step's script or click took it, checked first
                try:
                    here = b.js("location.href", 5) or ""
                except br.BrowserError:
                    here = ""
                _guard(b, ctx, {"url": here})
            if a == "open":
                url = (inp.get("url") or "").strip()
                if not url:
                    raise ToolError("open needs a url")
                view = _file_page(ctx, url)           # a file of this chat: through the agent's own viewer
                if view:
                    url = view
                    br._ok_local.setdefault(sid, set()).add(_origin(url))
                if "://" not in url:
                    url = ("http://" if url.startswith(("localhost", "127.")) else "https://") + url
                if not url.startswith(("http://", "https://")):
                    raise ToolError("only http and https pages, or a file of this chat (a path, or file://)")
                if inp.get("new_tab") and not fresh and b.js("location.href", 5) not in ("about:blank", "", None):
                    b.new_tab(url)
                else:
                    b.open(url)
                br._ok_local.setdefault(sid, set()).add(_origin(url))   # past the permission check: this one may stay
            elif a == "lens":
                _lens(b, ctx, inp)
            elif a == "my_tabs":
                ts = b.tab_info()
                return Result(f"Your tabs ({len(ts)}):\n" + "\n".join(
                    f"{t['n']}. {t['title'] or '(no title)'}  {t['url']}" + ("  ← you're in this one" if t["current"] else "")
                    for t in ts), display={"tabs": len(ts)})
            elif a in ("switch_tab", "close_tab"):
                n = inp.get("tab")
                if not isinstance(n, int):
                    raise ToolError(f"{a} needs tab: a number from my_tabs")
                (b.switch_tab if a == "switch_tab" else b.close_tab)(n)
            elif a == "click" and not isinstance(inp.get("ref"), int) and isinstance(inp.get("x"), (int, float)) \
                    and isinstance(inp.get("y"), (int, float)):
                k = b.view_scale()
                b.click_at(inp["x"] * k, inp["y"] * k)
            elif a == "find":
                q = (inp.get("text") or "").strip()
                if not q:
                    raise ToolError("find needs text: words from the link or button")
                b.outline()                       # numbers the page as it is now
                hits = b.find(q)
                return Result(("\n".join(hits) + ("\n(the first 40)" if len(hits) >= 40 else "")) if hits else
                              f"Nothing on the page matches {q!r}.")
            elif a == "key":
                if not (inp.get("text") or "").strip():
                    raise ToolError('key needs text: the keys, like "Enter" or "ctrl+a"')
                b.key(inp["text"])
            elif a == "wait":
                time.sleep(min(max(float(inp.get("seconds") or 2), 0.2), 10))
                b.settle(5)
            elif a == "js":
                code = inp.get("text") or ""
                if not code.strip():
                    raise ToolError("js needs text: the script")
                v = b.run_js(code)
                return Result(cut(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str), 20000) if v is not None else "(no value)")
            elif a in ("click", "hover", "type", "select"):
                if not isinstance(inp.get("ref"), int):
                    raise ToolError(f"{a} needs ref: an element's number from the latest outline")
                if a == "click":
                    b.click(inp["ref"])
                elif a == "hover":
                    b.hover(inp["ref"])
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
                o = _guard(b, ctx, b.outline())
                return Result([{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                            "data": base64.b64encode(img).decode()}},
                               {"type": "text", "text": a_note + f"Screenshot of {o['title'] or o['url']} ({o['url']}), {len(img) // 1024} kB. "
                                                       "The user sees it in the chat, under this step: no need to save or show it again."}],
                              display={"browser": o["url"], "title": o["title"]})
            o = _guard(b, ctx, b.outline())
        except br.BrowserError as e:
            msg = str(e)
            if msg.startswith("no element [") and b is not None:
                # the page changed since its numbers were read: its numbers now come with the error, no snapshot needed
                try:
                    o = _guard(b, ctx, b.outline())
                    msg = (f"no element [{inp.get('ref')}] on the page now (it changed, so its numbers did too). The page now, "
                           f"{o['title'] or o['url']} ({o['url']}), with its current numbers:\n" + cut("\n".join(o["actions"]) or "(none)", 8000))
                except Exception:
                    pass
            raise ToolError(msg)
        finally:
            if b is not None and getattr(b, "acting", 0):
                b.acting -= 1
        where = f"{'more below' if o['scroll'] + o['view'] < o['height'] - 4 else 'the end of the page'}"
        text = (f"{o['title']}\n{o['url']}\n\n{o['text']}" + (" …(cut)" if o["cut"] else "") +
                f"\n\n({where}; scrolled {o['scroll']}px of {o['height']}px)\n\nActions:\n" + ("\n".join(o["actions"]) or "(none)"))
        if getattr(b, "opened", False):
            b.opened = False
            text = "(That opened a new tab: you are in it now. The tab you left stays open: my_tabs lists them, switch_tab goes back.)\n\n" + text
        if fresh:
            text = ("(Browser: a tab of your own in the user's Chrome, signed in to their sites as them.)\n\n"
                    if b.mine else "(Browser: the fast headless one, a fresh profile signed in nowhere. A site that needs the "
                    "user's account: open it with as_me: true.)\n\n") + text
            if sid not in br._keep:
                text = ("(It closes when your turn ends. If the user wants it left open, to look at or use the page "
                        "themselves, pass keep_open: true, with this or any later step.)\n\n") + text
        return Result(cut(a_note + text, 40000), display={"browser": o["url"], "title": o["title"]})


LENS_JS = r"""(async (b64, type, name) => {
  const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
  const f = document.createElement('form');
  f.method = 'POST'; f.enctype = 'multipart/form-data'; f.action = 'https://lens.google.com/v3/upload?hl=en';
  f.style.display = 'none';
  const i = document.createElement('input'); i.type = 'file'; i.name = 'encoded_image'; f.append(i);
  const dt = new DataTransfer(); dt.items.add(new File([bytes], name, { type })); i.files = dt.files;
  document.body.append(f); f.submit(); return true;
})(%s, %s, %s)"""


def _lens(b, ctx, inp):
    """The picture, posted to Google Lens's own upload form from a Google page in the user's Chrome: the page builds the
    file from its bytes (no file access asked of Chrome), so it goes to Google and nowhere else."""
    import mimetypes
    from harness import browser as br
    if not getattr(b, "mine", False):
        raise ToolError("lens needs the user's own Chrome (Google turns the headless browser away): ask the user to "
                        "connect it in Settings > Browser. Don't upload their picture anywhere else to search with it.")
    raw = (inp.get("path") or "").strip()
    if not raw:
        raise ToolError("lens needs path: the picture to search with")
    p = ctx.path(raw)
    if not p.is_file():
        raise ToolError(f"no such file: {raw}")
    if p.stat().st_size > 20 * 1024 * 1024:
        raise ToolError("that picture is over 20 MB: Lens takes smaller ones")
    kind = mimetypes.guess_type(p.name)[0] or "image/png"
    if not kind.startswith("image/"):
        raise ToolError(f"{p.name} isn't a picture")
    b.open("https://www.google.com/?hl=en")
    data = base64.b64encode(p.read_bytes()).decode()
    b.js(LENS_JS % (json.dumps(data), json.dumps(kind), json.dumps(p.name)), 30)
    time.sleep(1.5)
    b.settle(20)
    try:                                       # Lens builds its results after the load: a little longer for them
        for _ in range(16):
            if (b.js("document.querySelectorAll('a[href^=\"http\"]').length", 4) or 0) > 15:
                break
            time.sleep(0.5)
    except br.BrowserError:
        pass


def file_path_of(url: str) -> str:
    """The path when `open` was given a file (file://..., /abs/path, ./rel, ~/...), else ""."""
    import urllib.parse
    u = (url or "").strip()
    if u.startswith("file://"):
        return urllib.parse.unquote(urllib.parse.urlsplit(u).path)
    return u if u.startswith(("/", "./", "../", "~/")) else ""


def _file_page(ctx, url: str) -> str:
    """A file of this chat opened by path or file://: its address in the agent's viewer, where it runs walled off as
    the Files panel shows it (its relative links work), so no server is needed. A file outside the chat is refused."""
    import os
    import urllib.parse
    p = file_path_of(url)
    if not p:
        return ""
    from harness.server import session_file
    f = session_file(ctx.agent, p)
    if f is None or not f.is_file():
        raise ToolError(f"{p}: not a file of this chat. The browser opens this chat's own files (its folder, the files "
                        "it made or was sent) by path; for anything else, serve it and open its http address")
    port = os.environ.get("BASALT_AGENT_PORT", "8081")
    return (f"http://127.0.0.1:{port}/api/sessions/{ctx.session.id}/view"
            + urllib.parse.quote(p if p.startswith("/") else "/" + p))


def _origin(url: str) -> str:
    import urllib.parse
    u = urllib.parse.urlsplit(url)
    return f"{u.scheme}://{u.netloc}".lower()


def _guard(b, ctx, o: dict) -> dict:
    """A page that reached this machine or the local network some way other than `open` (a link, a script, a redirect, a
    form) is sent back to a blank page: there it would count as this machine's own sites, the agent's own included, which
    `open` asks the user about first."""
    from harness import permissions
    url = o.get("url") or ""
    if url.startswith(("file:", "view-source:", "filesystem:", "chrome:", "devtools:")):
        try:
            b.open("about:blank")
        except Exception:
            pass
        raise ToolError(f"the page went to {url.split('?')[0][:120]}, which the browser here doesn't show (only http and https pages)")
    if not url.startswith(("http://", "https://")) or not permissions.private_url(url):
        return o
    from harness import browser as br
    if _origin(url) in br._ok_local.get(ctx.session.id, set()) \
            or permissions.own_server(url, getattr(ctx.agent, "cwd", "") or ""):
        return o
    try:
        b.open("about:blank")
    except Exception:
        pass
    raise ToolError(f"the page went to {url}, on this machine or the local network, without the user's OK, so it was "
                    "closed. If you need that page, open it with action open (the user is asked).")
