"""Updates: whether the fork on GitHub has moved ahead of this copy, for the Settings > Updates tab and the dot on the
menu. The branch this copy is on is fetched from its origin (the fork's GitHub repo) every few hours in the background;
only git's own fetch goes out, nothing about this machine. `basalt sync` takes what's new."""
from __future__ import annotations

import os
import subprocess
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EVERY = 6 * 3600
_state: dict = {}
_lock = threading.Lock()


def _git(*args: str, timeout: float = 10) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "true"}
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, timeout=timeout,
                          env=env, check=True).stdout.strip()


def _repo_url() -> str:
    """The origin as a web address, without any credentials in it."""
    u = _git("remote", "get-url", "origin")
    if "@" in u and u.startswith("https://"):
        u = "https://" + u.split("@", 1)[1]
    if u.startswith("git@"):
        u = "https://" + u[4:].replace(":", "/", 1)
    return u.removesuffix(".git")


def _look(fetch: bool) -> dict:
    try:
        branch = _git("symbolic-ref", "--quiet", "--short", "HEAD")
    except Exception:
        return {"ok": False, "error": "this copy isn't on a branch"}
    out = {"ok": True, "branch": branch, "head": _git("rev-parse", "--short", "HEAD")}
    try:
        out["repo"] = _repo_url()
    except Exception:
        return {"ok": False, "error": "this copy has no origin remote"}
    if fetch:
        try:
            _git("fetch", "--quiet", "origin", branch, timeout=45)
            out["checked"] = time.time()
        except Exception as e:
            out["fetch_error"] = (getattr(e, "stderr", "") or str(e)).strip().splitlines()[-1:] or ["fetch failed"]
            out["fetch_error"] = out["fetch_error"][0][:200]
    try:
        remote = f"origin/{branch}"
        behind = int(_git("rev-list", "--count", f"HEAD..{remote}"))
        ahead = int(_git("rev-list", "--count", f"{remote}..HEAD"))
        log = _git("log", "--format=%h%x09%ct%x09%s", "-n", "40", f"HEAD..{remote}") if behind else ""
        out.update(behind=behind, ahead=ahead, commits=[dict(zip(("id", "at", "subject"), (h, int(t), s)))
                                                        for h, t, s in (ln.split("\t", 2) for ln in log.splitlines() if ln)])
    except Exception:
        out.update(behind=0, ahead=0, commits=[], unknown=True)   # never fetched: origin's branch isn't known here yet
    return out


def _run(fetch: bool) -> None:
    global _state
    try:
        st = _look(fetch)
        if fetch and "checked" not in st:
            st["checked"] = _state.get("checked")
        elif not fetch:
            st["checked"] = _state.get("checked")
        _state = st
    except Exception as e:                                         # git missing, or a timeout
        _state = {**_state, "ok": False, "error": str(e)[:200]}


def state(check: bool = False) -> dict:
    """What is known now; a fetch starts behind it when the last one is old. check=True fetches and waits for it."""
    if check:
        with _lock:
            _run(True)
        return _state
    if not _state:
        _run(False)                                                # local answers at once, before any fetch
    if time.time() - (_state.get("checked") or 0) > EVERY and _lock.acquire(blocking=False):
        def go():
            try:
                _run(True)
            finally:
                _lock.release()
        threading.Thread(target=go, daemon=True).start()
    return _state
