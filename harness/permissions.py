"""What a tool call may do without asking. Modes as in Claude Code:

  default      reads run; edits and commands ask
  acceptEdits  reads and edits run; commands ask
  auto         everything runs, except a step that is hard to undo or reaches past this machine (see `risky`): it asks
  bypass       everything runs, never asking
  plan         reads only: edits and commands are refused until the plan is approved (ExitPlanMode)

Rules let a call through without asking: "Bash(git status:*)" (a command starting with these words), "Bash(npm test)"
(exactly this command), "Edit" or "Write" (every edit), "WebFetch(domain:docs.python.org)". They are kept per project
(the folder) and for everything, in ~/.basalt/agent/permissions.json. A few read-only commands run in any mode but plan
without a rule: ls, pwd, git status/diff/log/show, and the like, when they hold no redirection or chaining."""
from __future__ import annotations

import json
import os
import re
import shlex
import threading
from urllib.parse import urlsplit

from harness.store import HOME

MODES = ("default", "acceptEdits", "auto", "bypass", "plan")
FILE = HOME / "permissions.json"
_lock = threading.Lock()

SAFE = {("ls",), ("pwd",), ("cat",), ("head",), ("tail",), ("wc",), ("which",), ("echo",), ("date",), ("whoami",),
        ("file",), ("stat",), ("grep",), ("rg",), ("sort",), ("uniq",), ("cut",), ("tr",), ("nl",), ("diff",), ("jq",),
        ("basename",), ("dirname",), ("column",), ("true",), ("sleep",), ("du",), ("df",), ("tree",), ("uname",), ("env",), ("printenv",), ("realpath",),
        ("git", "status"), ("git", "diff"), ("git", "log"), ("git", "show"), ("git", "branch"), ("git", "remote"),
        ("git", "rev-parse"), ("git", "ls-files"), ("git", "blame"), ("git", "describe"), ("git", "tag")}


def _load() -> dict:
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return {"global": [], "projects": {}}


def rules_for(cwd: str) -> list[str]:
    d = _load()
    return list(d.get("global", [])) + list(d.get("projects", {}).get(cwd, []))


def add_rule(rule: str, cwd: str | None):
    with _lock:
        d = _load()
        lst = d.setdefault("projects", {}).setdefault(cwd, []) if cwd else d.setdefault("global", [])
        if rule not in lst:
            lst.append(rule)
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1))
        os.replace(tmp, FILE)


def remove_rule(rule: str, cwd: str | None):
    with _lock:
        d = _load()
        lst = d.get("projects", {}).get(cwd, []) if cwd else d.get("global", [])
        if rule in lst:
            lst.remove(rule)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1))
        os.replace(tmp, FILE)


def _words(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


SEPARATORS = {"|", "||", "&&", ";", "&", "|&"}
HARMLESS = re.compile(r"\d?>&\d|\d?>>?/dev/null|&>/dev/null")


def parts(command: str) -> list[list[str]] | None:
    """The simple commands a command line runs (`a | b && c` is three), each as its words; None when it does something
    a rule cannot vouch for: command substitution, a subshell, a redirect that writes or reads a file."""
    if "$(" in command or "`" in command or "<(" in command or ">(" in command:
        return None
    lx = shlex.shlex(HARMLESS.sub(" ", command.replace("\n", " ; ")), posix=True, punctuation_chars=";&|<>()")
    lx.whitespace_split = True
    try:
        toks = list(lx)
    except ValueError:
        return None
    out, cur = [], []
    for t in toks:
        if t in SEPARATORS:
            if cur:
                out.append(cur)
            cur = []
        elif set(t) <= set("<>()&|;"):
            return None                      # a redirect to a file, a subshell
        else:
            cur.append(t)
    if cur:
        out.append(cur)
    return out


def _plain(words: list[str]) -> list[str]:
    """The words with leading VAR=value assignments and git's global options (-C dir, -c k=v) left out."""
    w = list(words)
    while w and re.fullmatch(r"[A-Za-z_]\w*=.*", w[0]):
        w = w[1:]
    if w[:1] == ["git"]:
        rest = w[1:]
        while len(rest) >= 2 and rest[0] in ("-C", "-c"):
            rest = rest[2:]
        while rest and rest[0] in ("--no-pager", "-P"):
            rest = rest[1:]
        w = ["git"] + rest
    return w


def _safe(words: list[str]) -> bool:
    w = _plain(words)
    return tuple(w[:1]) in SAFE or tuple(w[:2]) in SAFE


def _rule_covers(arg: str, words: list[str]) -> bool:
    if arg.endswith(":*"):
        prefix = _words(arg[:-2])
        return _plain(words)[:len(prefix)] == prefix or words[:len(prefix)] == prefix
    return False


def _matches(rule: str, name: str, inp: dict, part: list[str] | None = None) -> bool:
    m = re.fullmatch(r"(\w+)(?:\((.*)\))?", rule.strip())
    if not m or m.group(1) != name:
        return False
    arg = m.group(2)
    if arg is None:
        return True
    if name == "Bash":
        cmd = inp.get("command", "").strip()
        if part is not None:
            return _rule_covers(arg, part)
        return cmd == arg.strip()
    if name == "WebFetch" and arg.startswith("domain:"):
        host = urlsplit(inp.get("url", "")).hostname or ""
        d = arg[7:]
        return host == d or host.endswith("." + d)
    return False


# ---- auto mode: what still asks ----
# a step that is hard to undo, reaches past this machine, or touches the system rather than the work. Matched on the
# command's words, so it errs toward asking; Bypass is there for when that's in the way
_RISKY_CMD = [
    (re.compile(r"^(sudo|su|doas|pkexec)$"), "runs as another user"),
    (re.compile(r"^(apt|apt-get|dpkg|dnf|yum|pacman|zypper|snap|flatpak|brew)$"), "changes the system's packages"),
    (re.compile(r"^(systemctl|service|shutdown|reboot|poweroff|halt|crontab|mkfs(\..*)?|fdisk|parted|dd|mount|umount)$"), "changes the system"),
    (re.compile(r"^(pkill|killall)$"), "stops processes by name, maybe not its own"),
    (re.compile(r"^(ssh|scp|sftp|rsync|ftp|nc|ncat|telnet)$"), "reaches another machine"),
]
_GIT_RISKY = {"push": "sends commits off this machine", "clean": "deletes untracked files for good",
              "filter-branch": "rewrites history", "reflog": None}
_UPLOAD = re.compile(r"^(-d|--data.*|-F|--form.*|-T|--upload-file|-X|--request|--post-data|--post-file|--json)$")


def _outside(path: str, cwd: str, sandboxed: bool) -> bool:
    if sandboxed:
        return False                    # the sandbox holds it
    if path in ("/", "~", "*", "..", ".") or path.startswith(("~", "../")) or path == "$HOME":
        return path != "."
    if not path.startswith("/"):
        return False
    try:
        c = os.path.realpath(cwd)
        return os.path.commonpath([os.path.realpath(path), c]) != c
    except ValueError:
        return True


def risky(tool, inp: dict, cwd: str, sandboxed: bool = False) -> str:
    """Why auto mode should still ask about this call, or "" when it may just run."""
    if tool.name == "Bash":
        cmd = inp.get("command", "")
        if re.search(r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(ba|z|da)?sh\b", cmd):
            return "runs a script straight from the internet"
        ps = parts(cmd) or [_words(p) for p in re.split(r"\|\||&&|[;|&\n]", cmd)]
        for p in ps:
            w = _plain(p)
            if not w:
                continue
            name = os.path.basename(w[0])
            for pat, why in _RISKY_CMD:
                if pat.match(name):
                    return f"`{name}` {why}"
            if name == "git" and len(w) > 1:
                sub = w[1]
                if _GIT_RISKY.get(sub):
                    return f"`git {sub}` {_GIT_RISKY[sub]}"
                if sub == "reset" and "--hard" in w:
                    return "`git reset --hard` throws away uncommitted work"
                if sub in ("checkout", "restore") and any(a in (".", "--") for a in w[2:]) and "-b" not in w:
                    return f"`git {sub}` can throw away uncommitted work"
                if sub == "branch" and any(a in ("-D", "--delete", "-d") for a in w[2:]):
                    return "`git branch -D` deletes a branch"
                if sub == "stash" and any(a in ("drop", "clear") for a in w[2:]):
                    return "`git stash drop` deletes saved work"
            if name in ("rm", "rmdir", "shred", "unlink"):
                if any(_outside(a, cwd, sandboxed) for a in w[1:] if not a.startswith("-")):
                    return f"`{name}` deletes something outside the project"
                if name == "rm" and not sandboxed and any(re.fullmatch(r"-[a-zA-Z]*[rR][a-zA-Z]*|--recursive", a) for a in w[1:]) \
                        and any(a in ("*", ".", "./") for a in w[1:]):
                    return "`rm -r` deletes everything here"
            if name in ("chmod", "chown", "chgrp", "mv", "cp", "ln") and any(_outside(a, cwd, sandboxed) for a in w[2:] if not a.startswith("-")) \
                    and name in ("chmod", "chown", "chgrp", "mv"):
                return f"`{name}` changes something outside the project"
            if name in ("curl", "wget", "http", "https") and any(_UPLOAD.match(a) for a in w[1:]):
                return f"`{name}` sends data off this machine"
            if name in ("npm", "pnpm", "yarn") and any(a in ("-g", "--global", "publish") for a in w[1:]):
                return f"`{name}` changes the system or publishes"
            if name in ("pip", "pip3", "uv", "pipx", "cargo", "gem") and "publish" in w or (name in ("twine",) and "upload" in w):
                return f"`{name}` publishes a package"
            if name in ("pip", "pip3") and "install" in w and ("--break-system-packages" in w or "--user" in w):
                return "`pip install` outside a virtual environment"
            if name == "gh" and len(w) > 2 and w[1] in ("pr", "issue", "release", "repo", "api") \
                    and w[2] in ("create", "merge", "close", "comment", "delete", "edit", "review", "upload") or (name == "gh" and len(w) > 1 and w[1] == "api" and any(a in ("-X", "--method", "-f", "-F") for a in w)):
                return "`gh` changes something on GitHub"
        return ""
    if tool.kind == "edit":
        p = inp.get("file_path") or inp.get("path") or ""
        if p and _outside(os.path.expanduser(p), cwd, sandboxed):
            return "edits a file outside the project"
    return ""


def decide(mode: str, tool, inp: dict, cwd: str, sandboxed: bool = False) -> tuple[str, str]:
    """("allow" | "ask" | "deny", why). An "ask" with a why is auto mode's: the step looked risky."""
    if tool.kind in ("read", "meta"):
        return "allow", ""
    if mode == "plan":
        return "deny", "plan mode: only reading until the plan is approved (present it with ExitPlanMode)"
    if mode == "bypass":
        return "allow", ""
    if mode == "auto":
        why = risky(tool, inp, cwd, sandboxed)
        if not why:
            return "allow", ""
        for r in rules_for(cwd):                       # a rule you added says yes to it already
            if _matches(r, tool.name, inp) or (tool.name == "Bash" and parts(inp.get("command", "")) and all(
                    _safe(p) or _matches(r, "Bash", inp, p) for p in parts(inp.get("command", "")))):
                return "allow", r
        return "ask", why
    if sandboxed and mode != "default":
        return "allow", ""
    if tool.kind == "edit" and mode == "acceptEdits":
        return "allow", ""
    rules = rules_for(cwd)
    if tool.name == "Bash":
        cmd = inp.get("command", "").strip()
        for r in rules:                                 # a rule for the exact command line
            if _matches(r, "Bash", inp):
                return "allow", r
        ps = parts(cmd)
        if ps:                                          # every part read-only or covered by a rule
            used = []
            for p in ps:
                if _safe(p):
                    continue
                hit = next((r for r in rules if _matches(r, "Bash", inp, p)), None)
                if not hit:
                    return "ask", ""
                used.append(hit)
            return "allow", ", ".join(dict.fromkeys(used))
        return "ask", ""
    for r in rules:
        if _matches(r, tool.name, inp):
            return "allow", r
    return "ask", ""


def suggest_rule(tool, inp: dict) -> str:
    """The rule an "always allow" answer adds: for a command its first word or two, for an edit every edit."""
    if tool.name == "Bash":
        ps = parts(inp.get("command", "")) or [_words(inp.get("command", ""))]
        risky = [p for p in ps if not _safe(p)] or ps        # name the part that needed asking, not `| head`
        w = _plain(risky[0]) if risky and risky[0] else []
        if not w:
            return "Bash"
        two = w[:2] if len(w) > 1 and re.fullmatch(r"[a-z][\w.-]*", w[1]) else w[:1]
        return f"Bash({' '.join(two)}:*)"
    if tool.name == "WebFetch":
        host = urlsplit(inp.get("url", "")).hostname
        return f"WebFetch(domain:{host})" if host else "WebFetch"
    return tool.name
