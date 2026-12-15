"""What a chat can reach (Basalt+): one ladder, each step allowing more than the one before.

  sandbox     sees and writes only its scratch folder: harness/sandbox.py's walled room, seen as /sandbox
  read        reads the whole computer (secrets hidden), writes only its scratch folder
  folders     reads the same, writes its scratch folder and the folders chosen for it
  everything  reads and writes anything the user can

The mode (permissions.py) says when it asks; this says what it can reach. Commands on the read and folders steps run
under bubblewrap (Walls): the system and home read-only, the writable places bound back in, secrets hidden. The file
tools, which run in this process, are held to the same by permissions.decide. A chat's access is kept in its meta as
`access` and `folders` (the first folder is where it works); older chats are read from `sandbox` and `root`."""
from __future__ import annotations

import os
import re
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


_SYSTEM = {"/" + d for d in ("bin", "boot", "dev", "etc", "lib", "lib32", "lib64", "proc", "root", "run", "sbin", "sys",
                             "usr", "var", "snap", "tmp")}


def folder_problem(folder: str) -> str:
    """Why a folder can't be one a chat writes in, or "" when it can: the whole computer or the home folder (that's
    Everything), a system folder, or one holding or inside keys and the agent's own data (a chat could rewrite its own
    access there)."""
    f = os.path.realpath(os.path.expanduser(folder))
    home = str(_H)
    shown = "~" + f[len(home):] if f == home or f.startswith(home + "/") else f
    if f in ("/", "/home", "/mnt", "/media", "/opt", "/srv") or f == home or f == os.path.dirname(home):
        return f"{shown} is too wide: pick a project folder inside it, or use Everything"
    if any(f == d or f.startswith(d + "/") for d in _SYSTEM):
        return f"{shown} is a system folder"
    for s in SECRETS:
        s = os.path.realpath(s)
        if f == s or f.startswith(s + "/"):
            return f"{shown} holds keys or the agent's own data"
        if s.startswith(f + "/"):
            return f"{shown} holds {s.replace(home, '~', 1)} (keys or the agent's own data): pick a folder inside it"
    if f == os.path.realpath(_H / ".basalt") or f.startswith(os.path.realpath(_H / ".basalt") + "/"):
        return f"{shown} is Basalt's own data"
    return ""


def scratch(meta: dict, sid: str) -> Path:
    """The chat's own scratch folder (a subagent's: its parent's)."""
    return (HOME / "sandboxes" / (meta.get("parent") or sid)).resolve()


def writable(meta: dict, sid: str) -> list[str]:
    """Where it may write without asking: its scratch folder, and on the folders step its folders."""
    step, folders = of(meta)
    out = [str(scratch(meta, sid))]
    if step in ("folders", "everything"):
        out += [os.path.realpath(os.path.expanduser(f)) for f in folders]
    return out


def secret(path: str) -> bool:
    """A path in a hidden place: a key, a token, a browser profile, the agent's own data (other chats, its keys). The
    chat's own scratch folder, though under ~/.basalt/agent, is not."""
    try:
        p = Path(os.path.realpath(os.path.expanduser(path)))
    except (OSError, ValueError):
        return False
    own = getattr(_cur, "scratch", "")
    if own and (p == Path(own) or Path(own) in p.parents):
        return False
    for d in getattr(_cur, "own", ()) or ():         # its own saved tool output (a long result, kept to read in parts)
        if p == Path(d) or Path(d) in p.parents:
            return False
    return any(p == s or s in p.parents for s in SECRETS)


_cur = threading.local()           # .scratch: the asking chat's scratch folder, for secret() (permissions.decide sets it)


JAIL = str(Path(__file__).with_name("jail.py"))
ALWAYS = {8080, 8081, 8443, 9222}       # Basalt, the agent, Basalt over Tailscale, a browser's remote control
OPEN = {53, 443}                         # name lookups; and https, which Tailscale's 443 here only forwards to text-to-speech


def taken_ports(ours: set[int] = frozenset()) -> set[int]:
    """The TCP ports this machine's services listen on, which a walled command may not connect to (harness/jail.py):
    every listening socket but those of the chats' own walled processes (ours: the pids of the bubblewrap processes
    the harness started, whose descendants count too), so a chat can still talk to the server it started."""
    kids: dict[int, list[int]] = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/stat") as f:
                    kids.setdefault(int(f.read().rsplit(")", 1)[1].split()[1]), []).append(int(d))
            except (OSError, IndexError, ValueError):
                pass
    tree, todo = set(), list(ours)
    while todo:
        p = todo.pop()
        if p not in tree:
            tree.add(p)
            todo += kids.get(p, [])
    mine = set()
    for p in tree:
        try:
            for fd in os.listdir(f"/proc/{p}/fd"):
                link = os.readlink(f"/proc/{p}/fd/{fd}")
                if link.startswith("socket:["):
                    mine.add(link[8:-1])
        except OSError:
            pass
    ports = set(ALWAYS)
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table) as f:
                for line in f.readlines()[1:]:
                    c = line.split()
                    if c[3] == "0A" and c[9] not in mine:          # LISTEN, not a chat's own
                        ports.add(int(c[1].rsplit(":", 1)[1], 16))
        except OSError:
            pass
    return ports - OPEN


# read once, as the harness starts: what a walled command runs through is this text, passed in whole (python3 -c), never
# the file, which a chat with write access to this folder could change before its next command
JAIL_CODE = Path(JAIL).read_text()


def jailed(argv: list[str], ours: set[int] = frozenset()) -> list[str]:
    """argv, run through the Landlock layer (harness/jail.py)."""
    return ["python3", "-I", "-c", JAIL_CODE, ",".join(map(str, sorted(taken_ports(ours)))), "--", *argv]


def _git_dirs(folder: str) -> list[str]:
    """The git folders of a repository at folder: its .git (or, for a worktree, the one .git names, and the main one)."""
    g = os.path.join(folder, ".git")
    out = []
    if os.path.isdir(g):
        out.append(g)
    elif os.path.isfile(g):
        try:
            with open(g) as f:
                d = f.read().split("gitdir:", 1)[1].strip()
            d = os.path.normpath(os.path.join(folder, d))
            out.append(d)
            with open(os.path.join(d, "commondir")) as f:
                out.append(os.path.normpath(os.path.join(d, f.read().strip())))
        except (OSError, IndexError):
            pass
    for d in list(out):
        mods = os.path.join(d, "modules")
        for root, dirs, files in os.walk(mods) if os.path.isdir(mods) else ():
            if "config" in files:
                out.append(root)
            dirs[:] = [x for x in dirs if x not in ("objects", "refs", "logs")]
    return out


def git_guarded(path: str) -> bool:
    """A git setting or hook: what git runs commands from (hooks, fsmonitor, filters, aliases). Git runs outside the
    walls too (the harness, the user's terminal), so a walled chat may not change them."""
    p = os.path.realpath(path)
    return bool(re.search(r"/\.git(/modules/.+)?/(hooks(/|$)|config$|config\.worktree$)|/\.git/worktrees/[^/]+/config\.worktree$", p))


class Walls:
    """Commands on the read and folders steps: everything read-only, the writable places bound back in, secrets hidden
    (an empty folder over each, /dev/null over a file), and git's settings and hooks read-only even in the chat's
    folders. Its own processes, /tmp, /dev/shm, cache and IPC; none of /run's sockets (docker, the system and session
    buses, keyrings, ssh and gpg agents). The network and the GPU stay; harness/jail.py then closes this machine's own
    services, abstract sockets and signals."""

    def __init__(self, writable: list[str], scratch: str = "", folders: list[str] = (), shown: list[str] = ()):
        self.writable, self.scratch, self.folders = writable, scratch, list(folders)
        self.shown = list(shown)       # read-only places under a hidden one: the files sent with this chat's messages

    def wrap(self, argv: list[str], cwd: str, binds: list[str] = ()) -> list[str]:
        args = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/dev/shm",
                "--unshare-pid", "--unshare-ipc", "--new-session"]   # no --die-with-parent: a background server outlives an agent restart
        for d in sorted(os.listdir("/dev")):                      # the GPU
            if d.startswith("nvidia") or d == "dri":
                args += ["--dev-bind", f"/dev/{d}", f"/dev/{d}"]
        # /run: none of the machine's sockets (docker's, which is root; the system and session buses, which can reboot
        # it or start programs outside; keyrings, ssh and gpg agents), only name lookups through systemd-resolved
        args += ["--tmpfs", "/run"]
        for keep in ("/run/systemd/resolve", "/run/nvidia-persistenced"):
            if os.path.isdir(keep):
                args += ["--ro-bind", keep, keep]
        own = [os.path.realpath(w) for w in [*self.writable, *binds] if w]
        mine = [w for w in own if not any(w == os.path.realpath(s) or w.startswith(os.path.realpath(s) + "/") for s in SECRETS)]
        for w in mine:                                  # the chosen folders first: a secret inside one stays hidden below
            if os.path.isdir(w):
                args += ["--bind", w, w]
        for s in SECRETS:
            if s.is_symlink():
                continue
            if s.is_dir():
                args += ["--tmpfs", str(s)]
            elif s.exists():
                args += ["--ro-bind", "/dev/null", str(s)]
        for w in own:                                   # then what sits under a hidden place: the scratch folder, the command's files
            if w not in mine and os.path.isdir(w):
                args += ["--bind", w, w]
        for r in self.shown:
            if os.path.isdir(r):
                args += ["--ro-bind", r, r]
        tmp, cache = os.path.join(self.scratch, ".tmp"), os.path.join(self.scratch, ".cache")
        for d in (tmp, cache):
            os.makedirs(d, exist_ok=True)
        args += ["--bind", tmp, "/tmp"]
        for f in self.folders:                          # git's settings and hooks: read-only in the chat's own folders too
            for g in _git_dirs(f):
                if os.path.isfile(os.path.join(g, "config")):
                    args += ["--ro-bind", os.path.join(g, "config"), os.path.join(g, "config")]
                hooks = os.path.join(g, "hooks")
                if os.path.isdir(hooks):
                    args += ["--ro-bind", hooks, hooks]
                elif os.path.isdir(g):
                    args += ["--tmpfs", hooks, "--remount-ro", hooks]
        args += ["--setenv", "XDG_CACHE_HOME", cache, "--setenv", "TMPDIR", "/tmp"]
        return args + ["--chdir", cwd if os.path.isdir(cwd) else "/"] + argv
