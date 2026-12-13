"""A sandbox session: a throwaway workspace, ~/.basalt/agent/sandboxes/<id>, which the agent sees as /sandbox. Commands
run under bubblewrap with only the workspace writable, the system read-only, its own /tmp, and no view of the home
folder; file tools may not leave the workspace. The network is shared (installing packages works)."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from harness.store import HOME
from harness.tools.base import ToolError

INSIDE = "/sandbox"
SHARED = "/shared"     # one folder every sandbox chat sees, ~/.basalt/agent/shared: for what outlasts a chat (lists, notes)
SHARED_HOST = HOME / "shared"
OLD = "/work"          # its name before: older sessions' history and scripts use it, so it still works


def _shared() -> Path:
    SHARED_HOST.mkdir(parents=True, exist_ok=True)
    return SHARED_HOST.resolve()


def available() -> bool:
    return shutil.which("bwrap") is not None


class Sandbox:
    def __init__(self, sid: str):
        self.root = (HOME / "sandboxes" / sid).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def host_path(self, p: str, cwd: str) -> Path:
        p = os.path.expanduser(p) if not p.startswith("~") else p.replace("~", INSIDE, 1)
        if p == SHARED or p.startswith(SHARED + "/"):
            SHARED_HOST.mkdir(parents=True, exist_ok=True)
            base = SHARED_HOST.resolve()
            q = (base / p[len(SHARED):].lstrip("/")).resolve()
            if q != base and base not in q.parents:
                raise ToolError(f"{p} is outside {SHARED}")
            return q
        top = next((t for t in (INSIDE, OLD) if p == t or p.startswith(t + "/")), None)
        if top:
            q = self.root / p[len(top):].lstrip("/")
        elif os.path.isabs(p):
            q = Path(p)
        else:
            q = Path(cwd) / p
        q = q.resolve()
        if q != self.root and self.root not in q.parents:
            raise ToolError(f"{p} is outside the sandbox; work under {INSIDE}")
        return q

    def inside_path(self, q: Path) -> str:
        q = Path(q)
        sh = SHARED_HOST.resolve()
        if q == sh or sh in q.parents:
            return SHARED + ("/" + str(q.relative_to(sh)) if q != sh else "")
        try:
            return INSIDE + "/" + str(q.relative_to(self.root)) if q != self.root else INSIDE
        except ValueError:
            return str(q)

    def inside_text(self, text: str) -> str:
        return text.replace(str(self.root), INSIDE).replace(str(SHARED_HOST.resolve()), SHARED)

    def wrap(self, argv: list[str], cwd: str, binds: list[tuple[str, str]] = ()) -> list[str]:
        inner = self.inside_path(Path(cwd)) if Path(cwd).is_relative_to(self.root) or Path(cwd).is_relative_to(_shared()) else INSIDE
        args = ["bwrap", "--unshare-all",   # no --die-with-parent: a background server outlives an agent restart (tools/shell.py adopts it)
                "--share-net", "--new-session",
                "--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc",
                "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/run",
                "--bind", str(self.root), INSIDE, "--symlink", INSIDE, OLD,
                "--bind", str(_shared()), SHARED, "--chdir", inner,
                "--setenv", "HOME", INSIDE, "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin",
                "--setenv", "TMPDIR", "/tmp"]
        for d in ("/bin", "/lib", "/lib64", "/sbin", "/lib32"):
            if os.path.islink(d):
                args += ["--symlink", os.readlink(d), d]
            elif os.path.isdir(d):
                args += ["--ro-bind", d, d]
        for d in ("/opt", "/snap"):
            if os.path.isdir(d):
                args += ["--ro-bind", d, d]
        rc = "/run/systemd/resolve"            # DNS through systemd-resolved
        if os.path.isdir(rc):
            args += ["--ro-bind", rc, rc]
        for src, dst in binds:                  # after /run's tmpfs, so they show inside it
            args += ["--bind", src, dst]
        return args + argv
