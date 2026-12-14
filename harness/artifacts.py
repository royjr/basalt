"""Artifacts: every file the agent made or changed, in every chat, newest first, for the Artifacts page. Read from the
chats' logs (the Write, Edit, MultiEdit and ApplyPatch calls that worked), so a file shows under the chat that made it;
a subagent's files show under its chat. Each chat's list is kept till its log grows."""
from __future__ import annotations

import os
import re
from pathlib import Path

from harness import access
from harness.sandbox import INSIDE, OLD
from harness.store import HOME

EDITS = ("Write", "Edit", "MultiEdit")
KINDS = {
    "page": (".html", ".htm"),
    "doc": (".md", ".markdown", ".txt", ".pdf", ".docx", ".rtf", ".tex"),
    "image": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif", ".bmp"),
    "data": (".csv", ".tsv", ".json", ".xlsx", ".yaml", ".yml", ".toml", ".xml", ".sql", ".db"),
    "media": (".mp3", ".wav", ".flac", ".ogg", ".mp4", ".webm", ".mov"),
}
_cache: dict[str, tuple[int, list[dict]]] = {}


def kind(name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    return next((k for k, exts in KINDS.items() if ext in exts), "code")


def _top(store, s):
    while s.meta.get("parent") and store.get(s.meta["parent"]):
        s = store.get(s.meta["parent"])
    return s


def _host(top, p: str) -> Path | None:
    """Where a path the agent named is on this machine: in its sandbox, or from the chat's folder."""
    try:
        if access.of(top.meta)[0] == "sandbox":
            root = (HOME / "sandboxes" / top.id).resolve()
            if not root.is_dir():
                return None
            q = p.replace("~", INSIDE, 1) if p.startswith("~") else p
            t = next((t for t in (INSIDE, OLD) if q == t or q.startswith(t + "/")), None)
            f = (root / q[len(t):].lstrip("/") if t else root / q.lstrip("/")).resolve()
            return f if root in f.parents else None
        return Path(top.meta.get("cwd") or str(Path.home()), os.path.expanduser(p)).resolve()
    except Exception:
        return None


def _of(store, s) -> list[dict]:
    """One chat's own writes (not its subagents'), as {path, host, t, edits}; kept till its log grows."""
    evs = s.events
    hit = _cache.get(s.id)
    if hit and hit[0] == len(evs):
        return hit[1]
    ok = {e.get("tool_use_id") for e in evs if e.get("kind") == "tool_result" and not e.get("is_error")}
    got: dict[str, dict] = {}
    for e in evs:
        if e.get("kind") != "assistant":
            continue
        for b in e.get("content") or []:
            if not isinstance(b, dict) or b.get("type") != "tool_use" or b.get("id") not in ok:
                continue
            inp = b.get("input") or {}
            paths = []
            if b.get("name") in EDITS and inp.get("file_path"):
                paths = [inp["file_path"]]
            elif b.get("name") == "ApplyPatch":
                paths = [(m.group(1) or m.group(2)).strip() for m in
                         re.finditer(r"^\*\*\* (?:Add|Update) File: (.+)$|^\*\*\* Move to: (.+)$", inp.get("patch", ""), re.M)]
            for p in paths:
                x = got.setdefault(p, {"path": p, "t": 0, "edits": 0})
                x["t"] = max(x["t"], e.get("t") or 0)
                x["edits"] += 1
    out = list(got.values())
    _cache[s.id] = (len(evs), out)
    return out


def listing(store, limit: int = 1500) -> list[dict]:
    """Every file made in every chat, newest first: one entry per file per chat."""
    seen: dict[tuple[str, str], dict] = {}
    for s in list(store.sessions.values()):
        own = _of(store, s)
        if not own:
            continue
        top = _top(store, s)
        for x in own:
            f = _host(top, x["path"])
            if f is None:
                continue
            key = (top.id, str(f))
            prev = seen.get(key)
            if prev:
                prev["t"] = max(prev["t"], x["t"]); prev["edits"] += x["edits"]
                continue
            st = f.stat() if f.is_file() else None
            seen[key] = {"sid": top.id, "chat": top.meta.get("title") or "Untitled chat", "path": x["path"],
                         "name": f.name, "kind": kind(f.name), "t": x["t"], "edits": x["edits"],
                         "exists": st is not None, "size": st.st_size if st else 0}
    return sorted(seen.values(), key=lambda x: -x["t"])[:limit]
