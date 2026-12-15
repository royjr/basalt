"""Every failure the agent hits, kept for the user to fix the harness by hand: a tool call that came back an error (and
what the agent did next, and whether that fixed it), and a turn that crashed. One JSON line per event in
~/.basalt/agent/failures.jsonl: a failure, then lines that add to it by its id. Nothing here is sent to the model."""
from __future__ import annotations

import json
import secrets
import threading
import time

from harness import store

FILE = store.HOME / "failures.jsonl"
_lock = threading.Lock()


def _put(rec: dict):
    try:
        with _lock:
            FILE.parent.mkdir(parents=True, exist_ok=True)
            with FILE.open("a") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass                                       # a log never costs the agent its work


def failed(session, kind: str, error: str, tool: str = "", args: dict | None = None, what: str = "") -> str:
    fid = secrets.token_hex(4)
    m = session.meta
    _put({"id": fid, "at": time.time(), "kind": kind, "chat": session.id, "title": m.get("title") or "",
          "agent": "daydream" if m.get("daydream") else "subagent" if m.get("parent") else "main",
          "model": m.get("model") or "", "tool": tool, "what": what,
          "args": {k: (v if not isinstance(v, str) or len(v) < 400 else v[:400] + "…") for k, v in (args or {}).items()},
          "error": (error or "")[:2000]})
    return fid


def then(fid: str, step: str):
    """What the agent did after the failure: its next calls, in order."""
    _put({"of": fid, "at": time.time(), "then": step[:300]})


def ended(fid: str, fixed: bool, how: str):
    _put({"of": fid, "at": time.time(), "fixed": fixed, "how": how[:300]})


def listing(limit: int = 200) -> list[dict]:
    """The failures, newest first, each with what came after it folded in."""
    if not FILE.exists():
        return []
    out: dict[str, dict] = {}
    for line in FILE.read_text(errors="replace").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if "id" in r:
            out[r["id"]] = {**r, "then": [], "fixed": None, "how": ""}
        elif r.get("of") in out:
            f = out[r["of"]]
            if "then" in r:
                f["then"].append(r["then"])
            else:
                f["fixed"], f["how"] = r.get("fixed"), r.get("how", "")
    return sorted(out.values(), key=lambda r: -r["at"])[:limit]


def clear():
    """The user fixed what was in it: start the log again."""
    with _lock:
        try:
            FILE.unlink()
        except FileNotFoundError:
            pass
