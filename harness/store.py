"""Sessions on disk: ~/.basalt/agent/sessions/<id>/meta.json (its settings) and log.jsonl (what happened, one event a
line). Every device watching a session gets the log so far and then each event live; the stream's pieces (text as it
is written, a command's output as it runs) go to the watchers only, the finished results go to the log too."""
from __future__ import annotations

import json
import os
import queue
import secrets
import threading
import time
from pathlib import Path

HOME = Path(os.environ.get("BASALT_AGENT_HOME") or Path.home() / ".basalt" / "agent")


def new_id() -> str:
    """A chat's id, and its address (/agent/ID): a UUID, time-ordered (version 7: the first 48 bits are the time in ms),
    so ids still sort by when they were made. Chats from before keep their older 20261213-131434-9aa82b form."""
    b = bytearray(int(time.time() * 1000).to_bytes(6, "big") + secrets.token_bytes(10))
    b[6] = 0x70 | (b[6] & 0x0F)                 # version 7
    b[8] = 0x80 | (b[8] & 0x3F)                 # the RFC 4122 variant
    h = b.hex()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def _access(m, i=0):
    from harness import access
    return access.of(m)[i]


class Session:
    seen_from = 0.0                         # the store's: read marks are kept from then on (see _seen_from)
    def __init__(self, sid: str, meta: dict | None = None):
        self.id = sid
        self.dir = HOME / "sessions" / sid
        self.lock = threading.RLock()
        self.gone = False          # deleted: a turn still finishing writes nothing more to its folder
        self.watchers: list[queue.Queue] = []
        # what is under way and not yet in the log: the reply being written and the output of running tools, so a
        # device that connects (or reloads) mid-turn sees it at once
        self.live = {"draft": {}, "outputs": {}}
        self.on_change = None               # the store's: a session's settings or state changed (the list shows it)
        if meta is not None:
            self.dir.mkdir(parents=True, exist_ok=True)
            self.meta = meta
            self.events: list[dict] = []
            self.save_meta()
        else:
            self.meta = json.loads((self.dir / "meta.json").read_text())
            self.events = []
            try:
                with open(self.dir / "log.jsonl") as f:
                    for line in f:
                        try:
                            self.events.append(json.loads(line))
                        except ValueError:
                            pass            # a line cut off by a crash
            except FileNotFoundError:
                pass

    # ---- settings ----
    def save_meta(self):
        with self.lock:
            self.meta["updated"] = time.time()
            if self.gone:
                return
            tmp = self.dir / "meta.json.tmp"
            tmp.write_text(json.dumps(self.meta, indent=1))
            os.replace(tmp, self.dir / "meta.json")
        self.emit("meta", {"meta": self.meta}, persist=False)
        if self.on_change:
            self.on_change(self)

    def mark_seen(self, t: float):
        """Read up to t, on whichever device: kept in meta without touching "updated" (that would make it news again),
        then told to every open page so their dots agree."""
        with self.lock:
            if t <= self.meta.get("seen", 0) or self.gone:
                return
            self.meta["seen"] = t
            tmp = self.dir / "meta.json.tmp"
            tmp.write_text(json.dumps(self.meta, indent=1))
            os.replace(tmp, self.dir / "meta.json")
        if self.on_change:
            self.on_change(self)

    def set(self, **kw):
        with self.lock:
            self.meta.update(kw)
        self.save_meta()

    # ---- events ----
    def add(self, kind: str, **data) -> dict:
        """A finished event: kept in the log and sent to the watchers."""
        with self.lock:
            ev = {"seq": len(self.events), "t": time.time(), "kind": kind, **data}
            self.events.append(ev)
            if self.gone:
                return ev
            with open(self.dir / "log.jsonl", "a") as f:
                f.write(json.dumps(ev) + "\n")
            self._send(ev)
        return ev

    def update(self, seq: int, **data):
        """Change a logged event (a permission answered, a background process ended): the log is rewritten."""
        with self.lock:
            data = {**data, "u": time.time()}           # when: a page that reconnects asks for what changed since
            self.events[seq].update(data)
            if self.gone:
                return
            tmp = self.dir / "log.jsonl.tmp"
            with open(tmp, "w") as f:
                for ev in self.events:
                    f.write(json.dumps(ev) + "\n")
            os.replace(tmp, self.dir / "log.jsonl")
            self._send({"kind": "update", "seq": seq, "data": data})

    def rewind(self, seq: int):
        """Back to just before event `seq`: it and everything after go from the log, and every page showing the
        session redraws it. What the agent did to files stays as it is."""
        with self.lock:
            del self.events[seq:]
            if self.gone:
                return
            tmp = self.dir / "log.jsonl.tmp"
            with open(tmp, "w") as f:
                for ev in self.events:
                    f.write(json.dumps(ev) + "\n")
            os.replace(tmp, self.dir / "log.jsonl")
            self.live = {"draft": {}, "outputs": {}}
            self._send({"kind": "rewound", "seq": seq})
        self.save_meta()

    def emit(self, kind: str, data: dict, persist: bool = False):
        if persist:
            self.add(kind, **data)
            return
        with self.lock:
            self._track(kind, data)
            self._send({"kind": kind, **data})

    def _track(self, kind: str, data: dict):
        lv = self.live
        if kind == "block_start":
            lv["draft"][data["index"]] = dict(data["block"])
        elif kind == "delta":
            b = lv["draft"].get(data["index"])
            if b is not None:
                key = {"text": "text", "thinking": "thinking", "input": "partial_input"}[data["type"]]
                b[key] = b.get(key, "") + data["text"]
        elif kind == "queued":                 # what you sent mid-turn, still waiting: shown again after a reload
            lv["queued"] = data
        elif kind == "draft_clear":
            lv["draft"] = {}
        elif kind == "tool_output":
            o = lv["outputs"].get(data["id"], "") + data["text"]
            lv["outputs"][data["id"]] = o[-60000:]
        elif kind == "tool_done":
            lv["outputs"].pop(data["id"], None)

    def _send(self, ev: dict):
        for q in list(self.watchers):
            try:
                q.put_nowait(ev)
            except queue.Full:
                self.watchers.remove(q)      # a stuck watcher reconnects and replays

    def watch(self, after: int = -1, since: float = 0) -> tuple[list[dict], list[dict], dict, queue.Queue, float]:
        """The logged events after `after`, the earlier ones changed after `since`, a snapshot of what is under way, a
        queue of what comes next, and the time of all this (the next `since`)."""
        with self.lock:
            q: queue.Queue = queue.Queue(maxsize=20000)
            self.watchers.append(q)
            snap = {"draft": [{**b, "_index": i} for i, b in sorted(self.live["draft"].items())], "outputs": dict(self.live["outputs"])}
            changed = [e for e in self.events if e["seq"] <= after and e.get("u", 0) > since] if since else []
            return ([e for e in self.events if e["seq"] > after], changed, json.loads(json.dumps(snap)), q,
                    time.time())

    def unwatch(self, q):
        with self.lock:
            if q in self.watchers:
                self.watchers.remove(q)

    def summary(self) -> dict:
        m = self.meta
        last = next((e for e in reversed(self.events) if e["kind"] in ("user", "assistant")), None)
        preview = ""
        if last:
            if last["kind"] == "user":
                preview = last.get("text", "")
            else:
                from harness.prompts import unsaid     # its hidden spoken line isn't shown
                preview = unsaid(" ".join(b.get("text", "") for b in last.get("content", []) if b.get("type") == "text"))
        return {"id": self.id, "title": m.get("title"), "cwd": m.get("cwd"), "sandbox": m.get("sandbox", False),
                "access": _access(m), "folders": _access(m, 1),
                "mode": "auto" if m.get("mode") == "acceptEdits" else m.get("mode"), "model": m.get("model"), "state": m.get("state", "idle"),
                "created": m.get("created"), "updated": m.get("updated"), "parent": m.get("parent"), "call": m.get("call"),
                "preview": preview[:200], "waiting": m.get("waiting", False), "archived": m.get("archived", False),
                "seen": m.get("seen") or (m.get("updated") or 0 if (m.get("updated") or 0) < self.seen_from else 0)}


def _seen_from() -> float:
    """When read marks began to be kept here: a chat last changed before then counts as read (each browser counted it so
    before, from when it first opened the page). Written once, so it stays the same across restarts."""
    f = HOME / "seen-from"
    try:
        return float(f.read_text())
    except (OSError, ValueError):
        t = time.time()
        try:
            f.write_text(str(t))
        except OSError:
            pass
        return t


class Store:
    def __init__(self):
        (HOME / "sessions").mkdir(parents=True, exist_ok=True)
        Session.seen_from = _seen_from()
        self.sessions: dict[str, Session] = {}
        self.lock = threading.Lock()
        self.watchers: list[queue.Queue] = []      # the session list's watchers
        for d in sorted((HOME / "sessions").iterdir()):
            if (d / "meta.json").is_file():
                try:
                    s = Session(d.name)
                    s.on_change = self._changed
                    self.sessions[d.name] = s
                except (ValueError, OSError):
                    pass

    def _changed(self, s: "Session"):
        if s.meta.get("hidden"):
            return
        self._send({"kind": "session", "session": s.summary()})

    def _send(self, ev: dict):
        for q in list(self.watchers):
            try:
                q.put_nowait(ev)
            except queue.Full:
                self.watchers.remove(q)

    def create(self, **meta) -> Session:
        sid = new_id()
        now = time.time()
        s = Session(sid, {"id": sid, "created": now, "updated": now, "state": "idle", **meta})
        s.on_change = self._changed
        with self.lock:
            self.sessions[sid] = s
        self._changed(s)
        return s

    def get(self, sid: str) -> Session | None:
        return self.sessions.get(sid)

    def children(self, sid: str) -> list[str]:
        """The subagent sessions a chat started, and theirs."""
        out = [k for k, s in list(self.sessions.items()) if s.meta.get("parent") == sid]
        return out + [g for k in out for g in self.children(k)]

    def delete(self, sid: str):
        import shutil
        with self.lock:
            s = self.sessions.pop(sid, None)
        if s:
            with s.lock:                               # a write under way finishes first; none follow
                s.gone = True
                shutil.rmtree(s.dir, ignore_errors=True)
            box = HOME / "sandboxes" / sid           # its sandbox goes with it; a subagent's is its parent's, kept
            if s.meta.get("sandbox") and not s.meta.get("parent") and box.parent == HOME / "sandboxes" and box.is_dir():
                shutil.rmtree(box, ignore_errors=True)
            self._send({"kind": "deleted", "id": sid})

    def list(self, hidden: bool = False) -> list[dict]:
        return sorted((s.summary() for s in self.sessions.values() if hidden or not s.meta.get("hidden")),
                      key=lambda x: -(x["updated"] or 0))
