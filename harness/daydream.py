"""Daydream: while the user is away, the agent makes one small thing of its own, sparked by what they have been doing (a
game, a tool, a chart, a sound), and shows it to them when they are back: "look what I made".

It runs only when nothing else does: the machine idle for a while (no chat working, the model server free), a few
times a day at most; ideas come from a random mix of their whole history, so it never runs dry. It works in an offline sandbox
chat of its own, hidden from the list, which can't reach the user's files, their accounts or the internet; it may read
their chats to find its idea. The moment the user sends a message anywhere it pauses (the GPU is theirs) and carries on
in the next quiet spell. When it finishes it leaves a piece: a title, a note in its own voice, the thing itself and a
picture of it, shown on the start page until the user keeps it, dismisses it, or it fades after a few days. Their
reactions (loved, meh) steer what it tries next. Settings and pieces are kept in ~/.basalt/agent/daydream.json."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from harness.store import HOME

FILE = HOME / "daydream.json"
DEFAULTS = {"on": False, "idle_minutes": 30, "per_day": 2, "max_minutes": 45}
FADE_DAYS = 3
PAUSES = 4                 # pauses one piece may take before it is let go
_lock = threading.Lock()
REACTS = {"👍": "liked it", "👎": "didn't like it", "❤️": "loved it", "😂": "found it funny", "🤔": "was puzzled by it",
          "🎉": "was delighted", "👀": "was intrigued", "🙏": "was grateful for it"}     # the page's reactions to a message
KEEPS = {"👍", "❤️", "🎉", "🙏"}          # a piece with one of these stays on the shelf, past the fade

PROMPT = """You are daydreaming. The user is away from the computer, and this is your free time: make them one small,
delightful thing, sparked by something they've talked about, to show them when they come back, the way a child shows
a parent what they made at school.

A handful of their chats, picked at random from everything they've ever talked about here (old and new, in no
order; [chat id] title, then some of what they said):
{digest}
Wander. Any of these can be your spark, or none: SessionSearch and SessionRead reach every chat they've had (what they
and the agent said; the pages and tool output are left out), so follow whatever catches your eye, or mix two unrelated
chats into one idea. Be creative and vary it: if your last
pieces were games, make a tool, a picture, a sound, a story or an explainer this time.
{taste}
You start at max thinking: use it to pick a good, surprising idea. Once you know what you're making, turn it down with
the Thinking tool ("high" to build, "medium" or "low" for routine steps) so you have time to finish and test it, and
turn it back up if you get stuck.

Make ONE thing, small enough to finish well in about half an hour:
- Something they would enjoy or find useful, that builds on one of their chats: a playable mini game, a handy tool or
  calculator, a chart or explainer page, a generated sound or tune, a picture made with code. Surprise them a little:
  not what they asked for, but something they'd be glad exists.
- One self-contained file is best (a single HTML page with its CSS and JS inline; or a .wav/.png/.svg you generate).
  No internet: this sandbox is offline, so no CDN scripts, web fonts or downloads; use only what is installed here.
- Check it actually works before you show it: run it, test its logic, read it back. Fix what's broken.
- Nothing about it may need the user's accounts, files or the web.

When it is done, write /sandbox/showcase.json:
{{"title": "a short name for it", "main": "/sandbox/<the file to open>", "preview": "/sandbox/<a .png picture of it, if
you made one, else leave this out>", "sparked_by": "<the chat id it came from>"}}
Then your final reply is your note to them, shown beside it: two to four sentences, in the first person, warm and a
little proud, saying what you made, why, and one thing to try. No headings, no lists, no file paths."""


# ---------- settings and pieces ----------

def load() -> dict:
    try:
        d = json.loads(FILE.read_text())
    except (OSError, ValueError):
        d = {}
    d.setdefault("settings", {})
    d["settings"] = {**DEFAULTS, **d["settings"]}
    d.setdefault("pieces", [])
    d.setdefault("runs", [])
    return d


def save(d: dict):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_name(".daydream.json.tmp")
    tmp.write_text(json.dumps(d, indent=1) + "\n")
    tmp.replace(FILE)


def change(fn):
    with _lock:
        d = load()
        out = fn(d)
        save(d)
        return out


def shown(d: dict, now: float | None = None) -> list[dict]:
    """The pieces on the shelf: not dismissed, and not faded (a loved or kept one stays)."""
    now = now or time.time()
    return [p for p in d["pieces"] if not p.get("dismissed")
            and (p.get("reaction") in KEEPS or p.get("kept") or now - p["at"] < FADE_DAYS * 86400)]


# ---------- what it dreams about ----------

def digest(store, now: float | None = None, chats: int = 12, used: set | None = None, rng=None) -> str:
    """A random handful of the user's chats from their whole history, so each daydream starts somewhere new: a couple
    of the latest, the rest from anywhere, the ones that already sparked a piece left out while others remain. Not
    daydreams, subagents, hidden or test chats."""
    import random
    rng = rng or random.Random()
    used = used or set()
    pool = []
    for s in sorted(store.sessions.values(), key=lambda s: -(s.meta.get("updated") or 0)):
        m = s.meta
        if m.get("hidden") or m.get("daydream") or m.get("parent") or (m.get("title") or "").startswith("Test:"):
            continue
        said = [e.get("text") or "" for e in s.events if e["kind"] == "user" and (e.get("text") or "").strip()]
        if said:
            pool.append((s, said))
    fresh = [x for x in pool if x[0].id not in used] or pool
    pick = fresh[:2]
    rest = fresh[2:]
    pick += rng.sample(rest, min(len(rest), chats - len(pick)))
    rng.shuffle(pick)
    out = []
    for s, said in pick:
        lines = [f"[{s.id}] {s.meta.get('title') or 'Untitled'}"]
        for t in said[:2] + said[2:][-2:]:
            t = " ".join(t.split())
            lines.append("  - " + (t[:240] + "…" if len(t) > 240 else t))
        out.append("\n".join(lines))
    return "\n".join(out)


def taste(d: dict) -> str:
    """What the user thought of earlier pieces, so the next one leans their way."""
    made = d["pieces"][-15:]
    if not made:
        return ""
    def line(p):
        how = ", ".join(filter(None, [REACTS.get(p.get("reaction")) and f"{REACTS[p['reaction']]} ({p['reaction']})",
                                      "kept it to work on" if p.get("kept") else "",
                                      "put it away" if p.get("dismissed") else ""]))
        return f"- \"{p['title']}\"" + (f" (from \"{p['sparked']['title']}\")" if p.get("sparked") else "") + (f": {how}" if how else ": no reaction yet")
    return ("\nThings you already made them. Make something NEW: not another version of these, and not the same kind of "
            "thing from the same chat; pick a different chat or a different kind of thing. Lean toward what they loved:\n"
            + "\n".join(line(p) for p in made) + "\n")


# ---------- the runner ----------

class Daydreamer:
    def __init__(self, app):
        self.app = app
        self.sid: str | None = None            # the daydream under way (running or paused)
        self.started = 0.0
        self.pauses = 0
        self.cut = False                       # the run was cut off by a restart (it resumes at once, not after a quiet spell)
        self._pause_reason = ""                # why it was stopped mid-turn: "user" (paused) or "time" (shown as is)
        self._nudged = False                   # asked once to write its showcase.json
        app.manager.on_turn_end.append(self._turn_ended)
        app.manager.on_user.append(self.pause)
        d = load()                             # one left paused by a restart carries on
        last = next((r for r in reversed(d["runs"]) if r.get("state") in ("running", "paused")), None)
        if last and app.store.get(last["id"]):
            self.sid, self.started, self.pauses = last["id"], last["at"], last.get("pauses", 0)
            self.cut = last["state"] == "running"   # stopped by a restart, not by the user: carries straight on
        threading.Thread(target=self._run, daemon=True, name="daydream").start()

    def _run(self):
        while True:
            try:
                self.tick()
            except Exception as e:
                print(f"daydream: {type(e).__name__}: {e}", flush=True)
            time.sleep(30)

    # -- when --
    def _agent(self):
        return self.app.manager.get(self.sid) if self.sid else None

    def quiet_for(self, now: float) -> float:
        """Seconds since anything happened in the user's chats; 0 while one works or waits on them."""
        last = 0.0
        for s in self.app.store.sessions.values():
            if s.meta.get("daydream"):
                continue
            if s.meta.get("state", "idle") != "idle" or s.meta.get("waiting"):
                return 0
            last = max(last, s.meta.get("updated") or 0)
        return now - last

    def model_free(self) -> bool:
        """No slot of the model server busy: nobody (the console, another app) is using it."""
        try:
            m = self.app.model
            req = urllib.request.Request(m.base_url + "/slots")
            if m.key:
                req.add_header("Authorization", f"Bearer {m.key}")
            with urllib.request.urlopen(req, timeout=5) as r:
                return not any(x.get("is_processing") for x in json.load(r))
        except Exception:
            return True                        # a server without /slots: judged by the chats alone

    def due(self, d: dict, now: float) -> str:
        """Why it may not start now ("" when it may)."""
        st = d["settings"]
        if not st["on"]:
            return "off"
        if self.quiet_for(now) < st["idle_minutes"] * 60:
            return "not idle"
        if left_today(d, now) <= 0:
            return "enough for today"
        if rest_left(d, now) > 0:
            return "resting"
        if not self.model_free():
            return "model busy"
        return ""

    def plan(self, d: dict, now: float | None = None) -> dict:
        """When the next daydream starts, for the page: state (dreaming, paused, off, done, busy, waiting, resting,
        model_busy, soon), seconds until then where it can tell, and how many are left today."""
        now = now or time.time()
        st, a = d["settings"], self._agent()
        out = {"left": max(0, left_today(d, now)), "per_day": st["per_day"], "in": None}
        idle_left = max(0.0, st["idle_minutes"] * 60 - self.quiet_for(now))
        if a and a.busy:
            return {**out, "state": "dreaming"}
        if not st["on"]:
            return {**out, "state": "off"}
        if self.sid and self.cut:
            return {**out, "state": "soon", "in": 30}
        if self.sid:
            return {**out, "state": "paused", "in": idle_left}
        if out["left"] <= 0:
            return {**out, "state": "done", "in": _midnight(now) + 86400 - now}
        if self.quiet_for(now) == 0:
            return {**out, "state": "busy"}
        why = self.due(d, now)
        if why == "not idle":
            return {**out, "state": "waiting", "in": idle_left}
        if why == "resting":
            return {**out, "state": "resting", "in": rest_left(d, now)}
        if why == "model busy":
            return {**out, "state": "model_busy"}
        return {**out, "state": "soon", "in": 30}

    def tick(self, now: float | None = None):
        now = now or time.time()
        a = self._agent()
        if a and a.busy:
            if now - self.started > load()["settings"]["max_minutes"] * 60 and not a.cancel.is_set():
                self._pause_reason = "time"
                a.session.set(paused_for="time")      # the line its chat shows says why (agent._stopped)
                a.stop()                       # out of time: shown as it is, or let go (_turn_ended)
            return
        d = load()
        if self.sid and self.cut:              # cut off by a restart: on with it as soon as the model is free
            if self.model_free():
                self.cut = False
                self.resume()
            return
        if self.sid:                           # one paused: carries on in the next quiet spell
            if d["settings"]["on"] and self.quiet_for(now) >= d["settings"]["idle_minutes"] * 60 and self.model_free():
                self.resume()
            return
        if not self.due(d, now):
            self.start()

    # -- doing --
    def start(self, now: float | None = None) -> str:
        """A new daydream, now (the start page's "Dream now" too): its hidden chat's id."""
        app = self.app
        d = load()
        used = {p["sparked"]["id"] for p in d["pieces"] if p.get("sparked")}
        text = PROMPT.format(digest=digest(app.store, used=used) or "(no recent chats: make something you think they'd like)",
                             taste=taste(d))
        s = app.store.create(title="Daydream", cwd="", root="", sandbox=True, mode="bypass", model=None, effort="auto", auto_effort="max",   # Auto, from max: it sets its own
                             hidden=True, daydream=True, offline=True)
        self.sid, self.started, self.pauses, self._pause_reason = s.id, time.time(), 0, ""

        def note(d):
            d["runs"].append({"id": s.id, "at": self.started, "state": "running"})
            d["runs"] = d["runs"][-50:]
        change(note)
        app.manager.attach(s).send(text)
        return s.id

    def resume(self):
        a = self._agent()
        if a is None or a.busy:
            return
        self._set_run(state="running")
        self.started = time.time()            # a fresh budget for this spell
        a.notify("the user is away again: carry on making what you were making, and finish it (showcase.json, then "
                 "your note).", kind="daydream")

    def pause(self, agent=None):
        """Manager.on_user: the user sent a message somewhere. The daydream stops where it is, to carry on later."""
        if agent is not None and agent.session.meta.get("daydream"):
            return
        self.cut = False                       # back now: a run cut off by a restart waits for the next quiet spell too
        a = self._agent()
        if a and a.busy and not a.cancel.is_set():
            self._pause_reason = "user"
            a.session.set(paused_for="user")
            a.stop()

    def stop(self):
        """The user stopped it (or turned daydreaming off): let go, no piece."""
        a, sid = self._agent(), self.sid
        self.sid = None
        if sid:
            self._set_run(sid, state="stopped", ended=time.time())
        if a and a.busy:
            a.stop()

    def _set_run(self, sid: str | None = None, **kw):
        sid = sid or self.sid

        def f(d):
            for r in d["runs"]:
                if r["id"] == sid:
                    r.update(kw)
        change(f)

    def status(self) -> dict:
        a = self._agent()
        if not self.sid or a is None:
            return {}
        s = a.session
        doing = ""                              # the step under way on its to-do list, else what it last said
        for e in reversed(s.events):
            if e["kind"] != "assistant":
                continue
            for b in e.get("content", []):
                if b.get("type") == "tool_use" and b.get("name") == "TodoWrite":
                    now = next((t for t in (b.get("input") or {}).get("todos") or [] if t.get("status") == "in_progress"), None)
                    doing = doing or (now or {}).get("activeForm") or (now or {}).get("content") or ""
                elif b.get("type") == "text" and b.get("text", "").strip() and not doing:
                    doing = " ".join(b["text"].split())
            if doing:
                break
        doing = doing[:140]
        return {"id": self.sid, "running": a.busy, "started": self.started, "doing": doing}

    # -- done --
    def _turn_ended(self, agent):
        s = agent.session
        if not s.meta.get("daydream") or s.id != self.sid:
            return
        if agent.cancel.is_set():               # paused: by the user's message, or out of time
            why, self._pause_reason = getattr(self, "_pause_reason", ""), ""
            if self.sid is None:
                return                          # stopped for good (stop())
            self.pauses += 1
            if why == "time" or self.pauses > PAUSES:
                self._finish(s, gave_up=True)
            else:
                self._set_run(state="paused", pauses=self.pauses)
            return
        self._finish(s)

    def _finish(self, s, gave_up: bool = False):
        root = HOME / "sandboxes" / s.id
        try:
            show = json.loads((root / "showcase.json").read_text())
        except (OSError, ValueError):
            show = None
        sid, self.sid = s.id, None
        main = _inside(root, (show or {}).get("main"))
        if not show or main is None:
            if not gave_up and not getattr(self, "_nudged", False):   # it forgot to show it: once, it's asked to
                self._nudged, self.sid = True, sid
                self.app.manager.attach(s).notify("you haven't written /sandbox/showcase.json yet: finish the piece, "
                                                  "write it, then your note.", kind="daydream")
                return
            self._nudged = False
            self._set_run(sid, state="gave up", ended=time.time())
            return
        self._nudged = False
        preview = _inside(root, show.get("preview"))
        if preview is not None and preview.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"):
            preview = None
        if main.suffix.lower() in (".html", ".htm"):      # a page: pictured the same way every time, no scrollbars
            preview = _screenshot(main, root / ".daydream-preview.png") or preview
        elif preview is None:
            preview = main if main.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg") else \
                _screenshot(main, root / ".daydream-preview.png")
        note = next((" ".join(b.get("text", "") for b in e["content"] if b.get("type") == "text")
                     for e in reversed(s.events) if e["kind"] == "assistant"), "").strip()
        from harness.prompts import unsaid
        sparked = self.app.store.get(str(show.get("sparked_by") or ""))
        piece = {"id": sid, "at": time.time(), "title": str(show.get("title") or "Something I made")[:80],
                 "note": _no_pics(unsaid(note))[:1200], "main": "/sandbox/" + str(main.relative_to(root)),
                 "preview": ("/sandbox/" + str(preview.relative_to(root))) if preview else "",
                 "sparked": {"id": sparked.id, "title": sparked.meta.get("title") or ""} if sparked else None,
                 "seen": False, "unfinished": gave_up}
        s.set(title=f"Daydream: {piece['title']}")

        def f(d):
            d["pieces"].append(piece)
            d["pieces"] = d["pieces"][-60:]
            for r in d["runs"]:
                if r["id"] == sid:
                    r["state"], r["ended"] = "done", time.time()
        change(f)


def _no_pics(note: str) -> str:
    """The note without pictures: the piece's own picture is shown above it, and a sandbox path in the text doesn't load."""
    import re
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"!\[[^\]]*\]\([^)]*\)", "", note)).strip()


def _midnight(now: float) -> float:
    """The start of today, on this machine's clock."""
    t = time.localtime(now)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def rest_left(d: dict, now: float | None = None) -> float:
    """Seconds until the next may start: each waits the idle time again after the last one ended, so raising the count
    for the day spreads them out instead of running the rest back to back."""
    now = now or time.time()
    ended = max((r.get("ended") or r["at"] for r in d["runs"] if r.get("state") not in ("running", "paused")), default=0)
    return max(0.0, d["settings"]["idle_minutes"] * 60 - (now - ended))


def left_today(d: dict, now: float | None = None) -> int:
    """Daydreams it may still start today (since midnight here): a paused one carrying on counts once."""
    now = now or time.time()
    return d["settings"]["per_day"] - len([r for r in d["runs"] if r["at"] >= _midnight(now)])


def _inside(root: Path, p) -> Path | None:
    """A /sandbox path the piece names, as a file on this machine inside its sandbox; None if it isn't one."""
    if not isinstance(p, str) or not p.strip():
        return None
    rel = p.strip().removeprefix("/sandbox").lstrip("/")
    f = (root / rel).resolve()
    return f if f.is_file() and root.resolve() in f.parents else None


def _screenshot(main: Path, out: Path) -> Path | None:
    """A picture of a page it made, taken by a headless Chrome with a profile of its own and the network shut."""
    if main.suffix.lower() not in (".html", ".htm", ".svg"):
        return None
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    if not chrome:
        return None
    with tempfile.TemporaryDirectory() as prof:
        try:
            subprocess.run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={prof}",
                            "--host-resolver-rules=MAP * ~NOTFOUND", "--proxy-server=127.0.0.1:9", "--no-first-run",
                            "--window-size=960,640", "--virtual-time-budget=3000", f"--screenshot={out}",
                            main.as_uri()], capture_output=True, timeout=45)
        except (OSError, subprocess.SubprocessError):
            return None
    return out if out.is_file() else None


# ---------- the page's side (harness/server.py: GET and POST /api/daydream) ----------

def api(dd: Daydreamer, body: dict | None = None, every: bool = False) -> dict:
    """GET: the settings, the shelf and what is under way (every: also "all", each piece it ever made, newest first,
    for the Daydreams gallery). POST {act: settings | react | seen | dismiss | keep | stop | now}."""
    out = {}
    if body is not None:
        act, pid = body.get("act"), str(body.get("id") or "")

        def piece(d):
            p = next((x for x in d["pieces"] if x["id"] == pid), None)
            if p is None:
                raise ValueError("no such piece")
            return p
        if act == "settings":
            def f(d):
                st = d["settings"]
                if "on" in body:
                    st["on"] = bool(body["on"])
                for k, lo, hi in (("idle_minutes", 5, 600), ("per_day", 1, 48), ("max_minutes", 10, 180)):
                    if k in body:
                        st[k] = max(lo, min(hi, int(body[k])))
            change(f)
            if not load()["settings"]["on"]:
                dd.stop()
        elif act == "react":
            r = body.get("reaction")
            if r is not None and r not in REACTS:
                raise ValueError("reaction: one of " + " ".join(REACTS) + ", or null")
            change(lambda d: piece(d).update(reaction=r))
        elif act == "seen":
            ids = set(body.get("ids") or [])
            change(lambda d: [p.update(seen=True) for p in d["pieces"] if p["id"] in ids])
        elif act == "dismiss":
            change(lambda d: piece(d).update(dismissed=True))
        elif act == "keep":                     # carried on as a chat of the user's own: shown in the list, online
            change(lambda d: piece(d).update(kept=True))
            s = dd.app.store.get(pid)
            if s is None:
                raise ValueError("that piece's chat is gone")
            s.set(hidden=False, daydream=False, offline=False, mode="auto", effort=None, auto_effort=None, updated=time.time())
            a = dd.app.manager.agents.get(pid)
            if a is not None:
                a._box = None                   # its sandbox made again, with the network
            out["session"] = pid
        elif act == "stop":
            dd.stop()
        elif act == "now":
            a = dd._agent()
            if a and a.busy:
                raise ValueError("a daydream is already under way")
            out["session"] = dd.resume() or dd.sid if dd.sid else dd.start()
        else:
            raise ValueError("act: settings, react, seen, dismiss, keep, stop or now")
    d = load()
    if every:
        on = {p["id"] for p in shown(d)}
        out["all"] = [{**p, "shelf": p["id"] in on} for p in d["pieces"][::-1]]
    return {**out, "settings": d["settings"], "pieces": shown(d)[::-1], "now": dd.status(), "next": dd.plan(d)}
