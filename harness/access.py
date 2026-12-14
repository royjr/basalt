"""What a chat can reach (Basalt+): one ladder, each step allowing more than the one before.

  sandbox     sees and writes only its scratch folder (and /shared): harness/sandbox.py's walled room, seen as /sandbox
  read        reads the whole computer (secrets hidden), writes only its scratch folder and /shared
  folders     reads the same, writes its scratch folder, /shared and the folders chosen for it
  everything  reads and writes anything the user can

The mode (permissions.py) says when it asks; this says what it can reach. Commands on the read and folders steps run
under bubblewrap (Walls): the system and home read-only, the writable places bound back in, secrets hidden. The file
tools, which run in this process, are held to the same by permissions.decide. A chat's access is kept in its meta as
`access` and `folders` (the first folder is where it works); older chats are read from `sandbox` and `root`."""
from __future__ import annotations

import os
import threading
from pathlib import Path

from harness.store import HOME

STEPS = ("sandbox", "read", "folders", "everything")
LABEL = {"sandbox": "Sandbox", "read": "Read", "folders": "Folders", "everything": "Everything"}
_H = Path.home()

# hidden on the read and folders steps (commands can't see them; the file tools ask): keys, tokens, browser profiles,
# other chats' logs and scratch folders. ~/.basalt itself (models, config) stays readable
SECRETS = [_H / p for p in (
    ".ssh", ".gnupg", ".aws", ".azure", ".config/gcloud", ".config/gh", ".git-credentials", ".netrc", ".password-store",
    ".local/share/keyrings", ".mozilla", ".config/google-chrome", ".config/chromium", ".config/BraveSoftware",
    ".config/microsoft-edge", ".docker/config.json", ".kube", ".claude", ".claude.json", ".codex", ".npmrc", ".pypirc",
    ".cache/huggingface/token", ".huggingface/token", ".vault-token", ".pgpass", ".my.cnf")] + [HOME]   # HOME: ~/.basalt/agent


def of(meta: dict) -> tuple[str, list[str]]:
    """(step, folders) for a chat: its own, or for an older chat, what it was (a sandbox, or a folder chat)."""
    step = meta.get("access")
    if step not in STEPS:
        step = "sandbox" if meta.get("sandbox") else "folders"
    folders = [f for f in (meta.get("folders") or []) if f]
    if not folders and not meta.get("sandbox") and (meta.get("root") or meta.get("cwd")):
        folders = [meta.get("root") or meta.get("cwd")]
    return step, folders


def scratch(meta: dict, sid: str) -> Path:
    """The chat's own scratch folder (a subagent's: its parent's)."""
    return (HOME / "sandboxes" / (meta.get("parent") or sid)).resolve()


def writable(meta: dict, sid: str) -> list[str]:
    """Where it may write without asking: its scratch folder, /shared, and on the folders step its folders."""
    from harness.sandbox import _shared
    step, folders = of(meta)
    out = [str(scratch(meta, sid)), str(_shared())]
    if step in ("folders", "everything"):
        out += [os.path.realpath(os.path.expanduser(f)) for f in folders]
    return out


def secret(path: str) -> bool:
    """A path in a hidden place: a key, a token, a browser profile, the agent's own data (other chats, its keys). The
    chat's own scratch folder and /shared, though under ~/.basalt/agent, are not."""
    try:
        p = Path(os.path.realpath(os.path.expanduser(path)))
    except (OSError, ValueError):
        return False
    own = getattr(_cur, "scratch", "")
    for ok in (HOME / "shared", Path(own) if own else None):
        if ok is not None and (p == ok.resolve() or ok.resolve() in p.parents):
            return False
    return any(p == s or s in p.parents for s in SECRETS)


_cur = threading.local()           # .scratch: the asking chat's scratch folder, for secret() (permissions.decide sets it)


class Walls:
    """Commands on the read and folders steps: everything read-only, the writable places bound back in, secrets
    hidden (an empty folder over each, /dev/null over a file). The network, the GPU and the processes stay shared: the
    walls are about files. /tmp and ~/.cache stay writable, as tools expect."""

    def __init__(self, writable: list[str]):
        self.writable = writable

    def wrap(self, argv: list[str], cwd: str, binds: list[str] = ()) -> list[str]:
        args = ["bwrap", "--ro-bind", "/", "/", "--dev-bind", "/dev", "/dev", "--proc", "/proc",
                "--bind", "/tmp", "/tmp", "--new-session"]
        cache = _H / ".cache"
        if cache.is_dir():
            args += ["--bind", str(cache), str(cache)]
        for s in SECRETS:
            if s.is_symlink():
                continue
            if s.is_dir():
                args += ["--tmpfs", str(s)]
            elif s.exists():
                args += ["--ro-bind", "/dev/null", str(s)]
        for w in list(self.writable) + list(binds):     # after the secrets: the scratch folder sits under ~/.basalt/agent
            if os.path.isdir(w):
                args += ["--bind", w, w]
        run = f"/run/user/{os.getuid()}"                # the desktop's sockets (dbus, sound) as they are
        if os.path.isdir(run):
            args += ["--bind", run, run]
        return args + ["--chdir", cwd if os.path.isdir(cwd) else "/"] + argv
