"""A sandbox session: a throwaway workspace, ~/.basalt/agent/sandboxes/<id>, which the agent sees as /sandbox. Commands
run under bubblewrap with only the workspace writable, the system read-only, its own /tmp (kept, at <workspace>/.tmp), and no view of the home
folder; file tools may not leave the workspace. The network is shared (installing packages works)."""
from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path

from harness.store import HOME
from harness.tools.base import ToolError

INSIDE = "/sandbox"
OLD = "/work"          # its name before: older sessions' history and scripts use it, so it still works


def root_of(sid: str) -> Path:
    """A chat's sandbox workspace on this machine (there or not)."""
    return (HOME / "sandboxes" / sid).resolve()


def available() -> bool:
    return shutil.which("bwrap") is not None


class Sandbox:
    def __init__(self, sid: str, offline: bool = False):
        self.offline = offline                  # a daydream's: no network at all (harness/daydream.py)
        self.root = (HOME / "sandboxes" / sid).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.tmp = self.root / ".tmp"           # its /tmp: kept between commands, and the file tools reach it too
        self.tmp.mkdir(exist_ok=True)

    def host_path(self, p: str, cwd: str) -> Path:
        p = os.path.expanduser(p) if not p.startswith("~") else p.replace("~", INSIDE, 1)
        top = next((t for t in (INSIDE, OLD) if p == t or p.startswith(t + "/")), None)
        if top:
            q = self.root / p[len(top):].lstrip("/")
        elif p == "/tmp" or p.startswith("/tmp/"):
            q = self.tmp / p[len("/tmp"):].lstrip("/")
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
        if q == self.tmp or self.tmp in q.parents:
            return "/tmp" + ("/" + str(q.relative_to(self.tmp)) if q != self.tmp else "")
        try:
            return INSIDE + "/" + str(q.relative_to(self.root)) if q != self.root else INSIDE
        except ValueError:
            return str(q)

    def inside_text(self, text: str) -> str:
        return text.replace(str(self.tmp), "/tmp").replace(str(self.root), INSIDE)

    def wrap(self, argv: list[str], cwd: str, binds: list[tuple[str, str]] = ()) -> list[str]:
        inner = self.inside_path(Path(cwd)) if Path(cwd).is_relative_to(self.root) else INSIDE
        args = ["bwrap", "--unshare-all",   # no --die-with-parent: a background server outlives an agent restart (tools/shell.py adopts it)
                *([] if self.offline else ["--share-net"]), "--new-session",
                "--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc",
                "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/run",
                "--bind", str(self.root), INSIDE, "--symlink", INSIDE, OLD,
                "--bind", str(self.tmp), "/tmp",
                "--chdir", inner,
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


TMP_DAYS = 7


def sweep_tmp(busy=lambda sid: False, days: float = TMP_DAYS) -> int:
    """Each sandbox's /tmp loses what nobody touched for `days`; a chat at work is left alone. Only /tmp: the files a
    chat keeps (under /sandbox) are never touched, so going back to an old chat finds them as they were."""
    cut, gone = time.time() - days * 86400, 0
    top = HOME / "sandboxes"
    for box in (top.iterdir() if top.is_dir() else ()):
        tmp = box / ".tmp"
        if not tmp.is_dir() or busy(box.name):
            continue
        for d, dirs, files in os.walk(tmp, topdown=False, followlinks=False):
            for f in files:
                q = Path(d) / f
                try:
                    if q.lstat().st_mtime < cut:
                        q.unlink()
                        gone += 1
                except OSError:
                    pass
            for x in dirs:                      # folders left empty, and old
                q = Path(d) / x
                try:
                    if not q.is_symlink() and q.lstat().st_mtime < cut and not any(q.iterdir()):
                        q.rmdir()
                except OSError:
                    pass
    return gone


def start_sweeper(busy) -> None:
    """At start, then every six hours."""
    def run():
        while True:
            try:
                sweep_tmp(busy)
            except Exception as e:
                print(f"sandbox tmp sweep: {type(e).__name__}: {e}", flush=True)
            time.sleep(6 * 3600)
    threading.Thread(target=run, daemon=True, name="tmp-sweep").start()
