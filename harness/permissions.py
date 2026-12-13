"""What a tool call may do without asking. Modes as in Claude Code:

  default      reads run; edits and commands ask
  acceptEdits  reads and edits run; commands ask
  auto         everything runs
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

MODES = ("default", "acceptEdits", "auto", "plan")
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


def decide(mode: str, tool, inp: dict, cwd: str, sandboxed: bool = False) -> tuple[str, str]:
    """("allow" | "ask" | "deny", why)."""
    if tool.kind in ("read", "meta"):
        return "allow", ""
    if mode == "plan":
        return "deny", "plan mode: only reading until the plan is approved (present it with ExitPlanMode)"
    if mode == "auto" or (sandboxed and mode != "default"):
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
