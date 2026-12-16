"""What a tool call may do without asking. Four modes, which say when it asks (harness/access.py says what it can reach):

  default      (shown as Ask) reads run; edits and commands ask
  auto         everything runs, except a step that is hard to undo, reaches past this machine (see `risky`) or past the
               chat's access: it asks
  bypass       everything runs, never asking; a step past the chat's access is refused
  plan         reads only: edits and commands are refused until the plan is approved (ExitPlanMode)

Accept edits, an older mode, reads as auto. Under every mode a few machine-wrecking commands never run (`catastrophic`).

Rules let a call through without asking: "Bash(git status:*)" (a command starting with these words), "Bash(npm test)"
(exactly this command), "Edit" or "Write" (every edit), "WebFetch(domain:docs.python.org)". They are kept per project
(the folder) and for everything, in ~/.basalt/agent/permissions.json. A few read-only commands run in every mode, plan
too, without a rule: ls, pwd, cat, grep, git status/diff/log/show, and the like, piped into each other or not, when
they hold no redirection to a file or command substitution.

Ask and deny rules, kept the same way, say the opposite, and win over everything: a deny rule refuses the call in every
mode (Bypass too), an ask rule asks even where the mode would let it run. Deny before ask before allow. Beside the forms
above they take patterns: a path for the file tools, with * (within a folder) and ** (any depth), matched from the
project or as given, and a name with no slash matching that file in any folder: "Read(.env*)", "Edit(src/**)",
"Read(**/*.pem)". "Edit" names every edit tool (Write, MultiEdit, NotebookEdit, ApplyPatch) and "Read" every reading
one (Glob, Grep). A command takes a * pattern too: "Bash(rm -rf *)", matched on each command a line runs."""
from __future__ import annotations

import json
import itertools
import os
import re
import shlex
import threading
from urllib.parse import urlsplit

from harness.store import HOME

MODES = ("default", "auto", "bypass", "plan")   # shown as Ask, Auto, Bypass, Plan
FILE = HOME / "permissions.json"
_lock = threading.Lock()

SAFE = {("ls",), ("pwd",), ("cat",), ("head",), ("tail",), ("wc",), ("which",), ("echo",), ("date",), ("whoami",),
        ("file",), ("stat",), ("grep",), ("rg",), ("sort",), ("uniq",), ("cut",), ("tr",), ("nl",), ("diff",), ("jq",),
        ("basename",), ("dirname",), ("column",), ("true",), ("sleep",), ("du",), ("df",), ("tree",), ("uname",), ("printenv",), ("realpath",),
        ("git", "status"), ("git", "diff"), ("git", "log"), ("git", "show"), ("git", "branch"), ("git", "remote"),
        ("git", "rev-parse"), ("git", "ls-files"), ("git", "blame"), ("git", "describe"), ("git", "tag")}


def _load() -> dict:
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return {"global": [], "projects": {}}


KINDS = ("allow", "ask", "deny")


def _book(d: dict, kind: str) -> dict:
    """The allow rules sit at the top of the file (as they always have); ask and deny rules under their own key."""
    return d if kind == "allow" else d.setdefault(kind, {"global": [], "projects": {}})


def rules_for(cwd: str, kind: str = "allow") -> list[str]:
    b = _book(_load(), kind)
    return list(b.get("global", [])) + list(b.get("projects", {}).get(cwd, []))


def _save(d: dict):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1))
    os.replace(tmp, FILE)


def valid(rule: str) -> bool:
    return bool(re.fullmatch(r"\w+(\(.+\))?", rule.strip()))


def add_rule(rule: str, cwd: str | None, kind: str = "allow"):
    if kind not in KINDS or not valid(rule):
        raise ValueError(f"not a rule: {rule!r} (a tool name, optionally with a pattern in brackets: Bash(npm test:*), Read(.env*))")
    with _lock:
        d = _load()
        b = _book(d, kind)
        lst = b.setdefault("projects", {}).setdefault(cwd, []) if cwd else b.setdefault("global", [])
        if rule.strip() not in lst:
            lst.append(rule.strip())
        _save(d)


def remove_rule(rule: str, cwd: str | None, kind: str = "allow"):
    with _lock:
        d = _load()
        b = _book(d, kind)
        lst = b.get("projects", {}).get(cwd, []) if cwd else b.get("global", [])
        if rule in lst:
            lst.remove(rule)
        _save(d)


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


# commands that run another command: what matters is the one they run (`env sudo rm` is sudo, not env). Each with the
# options that take a value, so `timeout 5 rm` and `nice -n 5 rm` reach the rm
_WRAPPERS = {"env": {"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}, "nice": {"-n", "--adjustment"},
             "time": {"-f", "--format", "-o", "--output"}, "nohup": set(), "timeout": {"-s", "--signal", "-k", "--kill-after"},
             "stdbuf": {"-i", "-o", "-e"}, "ionice": {"-c", "-n", "-p"}, "xargs": {"-I", "-n", "-P", "-L", "-d", "-a", "-E", "-s"},
             "command": set(), "builtin": set(), "exec": {"-a"}, "chronic": set(), "setsid": set(), "unbuffer": set(),
             "caffeinate": set(), "systemd-run": set(), "flock": {"-w", "-E"}, "watch": {"-n", "-d"}, "taskset": set()}
_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "}", "(", ")", "done", "fi", "time"}


def _plain(words: list[str]) -> list[str]:
    """The words with leading VAR=value assignments, shell keywords (`do rm x` in a loop is rm), wrapper commands (`env`,
    `nice`, `timeout 5`, `xargs`: the command they run counts) and git's global options (-C dir, -c k=v) left out."""
    w = list(words)
    while w:
        if re.fullmatch(r"[A-Za-z_]\w*=.*", w[0]) or w[0] in _KEYWORDS:
            w = w[1:]
            continue
        name = os.path.basename(w[0])
        if name in _WRAPPERS:
            takes, w = _WRAPPERS[name], w[1:]
            if name in ("timeout",) and w and not w[0].startswith("-"):
                w = w[1:] if re.fullmatch(r"[\d.]+[smhd]?", w[0]) else w        # its duration
            while w and (w[0].startswith("-") or re.fullmatch(r"[A-Za-z_]\w*=.*", w[0])):
                opt = w.pop(0)
                if opt in takes and w:
                    w.pop(0)
                if name == "timeout" and w and re.fullmatch(r"[\d.]+[smhd]?", w[0]):
                    w.pop(0)
            continue
        break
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
    if w[:1] == ["git"] and any(re.match(r"GIT_\w+=", a) or a in ("-c", "--config-env") or a.startswith("--config-env=")
                                or a.startswith("--exec-path") for a in words):
        return False                             # settings given to git as it runs can make even git log run a program
    if not w:                                    # only a wrapper (`env` alone prints the environment)
        return bool(words) and os.path.basename(words[0]) in ("env", "time", "true")
    if w[:2] == ["git", "branch"] and any(a in ("-d", "-D", "--delete", "-m", "-M", "--move", "-c", "-C", "--copy", "-f", "--force",
                                                "--set-upstream-to", "-u", "--unset-upstream", "--edit-description") for a in w[2:]):
        return False                             # git branch lists branches; these change them
    if w[:2] == ["git", "tag"] and any(a in ("-d", "--delete", "-f", "--force") for a in w[2:]):
        return False
    if w[:2] == ["git", "remote"] and any(a not in ("-v", "--verbose", "show", "get-url", "--push", "--all") and not a.startswith("-")
                                          for a in w[2:3]):
        return False                             # git remote lists remotes; add, set-url, rename, remove change them
    if w[:2] == ["git", "tag"] and not any(a in ("-l", "--list") for a in w[2:]) and any(a in ("-d", "--delete", "-f", "--force", "-a", "-s", "-m") or not a.startswith("-") for a in w[2:]
                                       if a not in ("-l", "--list", "-n", "--sort", "--contains", "--points-at")):
        return False                             # git tag lists tags; with a name or these it makes or deletes one
    if w[:1] == ["sort"] and any(a in ("-o", "--output") or a.startswith(("-o", "--output=")) for a in w[1:]):
        return False                             # sort -o writes a file
    if w[:1] == ["uniq"] and len([a for a in w[1:] if not a.startswith("-")]) > 1:
        return False                             # uniq IN OUT writes OUT
    if w[:1] == ["git"] and any(a == "--output" or a.startswith("--output=") or a in ("--ext-diff", "--textconv") for a in w[1:]):
        return False                             # git diff/log --output writes a file; an external diff runs a program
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


# ---- ask and deny rules: patterns on paths and commands ----
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "ApplyPatch"}
READ_TOOLS = {"Read", "Glob", "Grep"}


def _glob(pat: str) -> re.Pattern:
    out, i = "", 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pat.startswith("**", i):
            out += ".*"
            i += 2
        elif pat[i] == "*":
            out += "[^/]*"
            i += 1
        elif pat[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pat[i])
            i += 1
    return re.compile(out + r"/?")


def _paths(name: str, inp: dict) -> list[str]:
    """The files a call touches, as given."""
    if name == "ApplyPatch":
        # stripped as the patch tool strips them: a path padded with spaces must not read as a relative one
        return [m.strip() for m in re.findall(r"^\*\*\* (?:(?:Update|Add|Delete) File|Move to):(.+)$", inp.get("patch") or inp.get("input") or "", re.M) if m.strip()]
    return [p for k in ("file_path", "notebook_path", "path") if isinstance(p := inp.get(k), str) and p]


def path_matches(pat: str, path: str, cwd: str) -> bool:
    pat = os.path.expanduser(pat.strip())
    full = os.path.normpath(os.path.join(cwd, os.path.expanduser(path))) if not path.startswith("/") else os.path.normpath(path)
    cands = {full, os.path.normpath(path)}
    if cwd.startswith("/"):
        try:
            rel = os.path.relpath(full, cwd)
            if not rel.startswith(".."):
                cands.add(rel)
        except ValueError:
            pass
    if "/" not in pat:                                  # a bare name: that file (or folder) in any folder
        return any(_glob(pat).fullmatch(seg) for c in cands for seg in c.split("/") if seg)
    rx = _glob(pat)
    return any(rx.fullmatch(c) or c.startswith(pat.rstrip("/") + "/") for c in cands)


def _commands(cmd: str, depth: int = 0) -> list[str]:
    """Each command a line runs, as text, with those inside $(...), backticks and `bash -c` too."""
    ps = parts(cmd)
    out = [" ".join(_plain(p)) for p in ps] if ps else [c.strip() for c in re.split(r"\|\||&&|[;|&\n]", cmd) if c.strip()]
    out.append(cmd.strip())
    if depth < 4:
        for sub in _substitutions(cmd):
            out += _commands(sub, depth + 1)
    return out


def pattern_hit(rule: str, tool, inp: dict, cwd: str) -> bool:
    """Whether an ask or deny rule names this call: these match broadly (what a command runs inside it, any edit tool
    for "Edit"), since they are there to stop something."""
    m = re.fullmatch(r"(\w+)(?:\((.*)\))?", rule.strip())
    if not m:
        return False
    rname, arg = m.group(1), m.group(2)
    name = tool.name
    named = rname == name or (rname == "Edit" and name in EDIT_TOOLS) or (rname == "Read" and name in READ_TOOLS)
    if not named:
        return False
    if arg is None:
        return True
    if name == "Bash":
        cmds = _commands(inp.get("command", ""))
        if arg.endswith(":*"):
            prefix = _words(arg[:-2])
            return any(_words(c)[:len(prefix)] == prefix for c in cmds)
        rx = re.compile(".*".join(re.escape(x) for x in arg.strip().split("*")))
        return any(rx.fullmatch(c) for c in cmds)
    if name == "WebFetch" and arg.startswith("domain:"):
        return _matches(rule, name, inp)
    return any(path_matches(arg, p, cwd) for p in _paths(name, inp))


def rule_verdict(tool, inp: dict, cwd: str) -> tuple[str, str]:
    """("deny" | "ask", the rule) when an ask or deny rule names the call, else ("", "")."""
    for kind in ("deny", "ask"):
        for r in rules_for(cwd, kind):
            if pattern_hit(r, tool, inp, cwd):
                return kind, r
    return "", ""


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


_own = threading.local()                # .scratch: the asking chat's own scratch folder (decide sets it)


def _outside(path: str, cwd: str, sandboxed: bool, follow: bool = True) -> bool:
    """True when the path, relative ones read against cwd and every `..` and link followed, leaves cwd, and isn't in the
    chat's own scratch folder (~/.basalt/agent/sandboxes/<its id>: every chat may write there, whatever its project)."""
    if sandboxed:
        return False                    # the sandbox holds it
    if path in ("*", "$HOME") or path.startswith(("$HOME/", "${HOME}")):
        return True
    try:
        c = os.path.realpath(cwd)
        f = os.path.join(c, os.path.expanduser(path))
        # follow=False: the path itself, not where a link at its end points (rm and mv act on the link)
        f = os.path.realpath(f) if follow else os.path.join(os.path.realpath(os.path.dirname(f)), os.path.basename(f))
        if os.path.commonpath([f, c]) == c:
            return False
        own = getattr(_own, "scratch", "")
        return not any(w and os.path.commonpath([f, w]) == w for w in [own, *getattr(_own, "writable", ())])
    except ValueError:
        return True


def _substitutions(cmd: str) -> list[str]:
    """The commands inside $(...), backticks, <(...) and >(...), and the script of `bash -c "..."`: they run too."""
    out, i = [], 0
    while i < len(cmd):
        if cmd.startswith(("$(", "<(", ">("), i) and not cmd.startswith("$((", i):
            depth, j = 1, i + 2
            while j < len(cmd) and depth:
                depth += {"(": 1, ")": -1}.get(cmd[j], 0)
                j += 1
            out.append(cmd[i + 2:j - 1])
            i = j
        else:
            i += 1
    out += re.findall(r"`([^`]*)`", cmd)
    for w in (parts(cmd) or [_words(p) for p in re.split(r"\|\||&&|[;|&\n]", cmd)]):
        p = _plain(w)
        if p and os.path.basename(p[0]) in ("bash", "sh", "zsh", "dash", "ksh"):
            # -c, or -c among other short flags (-lc, -ec, -xc): the next word is a script
            k = next((i for i, a in enumerate(p[1:], 1) if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", a)), None)
            if k is not None and k + 1 < len(p):
                out.append(p[k + 1])
        if p and os.path.basename(p[0]) == "eval":
            out.append(" ".join(p[1:]))
    return out


def private_url(url: str) -> bool:
    """True when the URL's host is this machine or the local network (loopback, private, link-local and the like, on any
    address the name resolves to), or can't be resolved: a fetch there reaches more than the public web."""
    import ipaddress
    import socket
    host = (urlsplit(url).hostname or "").strip("[]").lower()
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
        return True
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(host, None)}
    except (OSError, UnicodeError):
        return True
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified \
                or (ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10")):      # carrier-grade NAT: the tailnet
            return True
    return False


def _file_open(inp: dict) -> bool:
    """Browser open given a file (a path or file://): the tool shows only this chat's own files, through its viewer."""
    from harness.tools.browser import file_path_of
    return inp.get("action", "open") == "open" and bool(file_path_of(inp.get("url", "")))


def own_server(url: str, cwd: str) -> bool:
    """True when the URL is a page this chat serves itself: on this machine (loopback or one of its own addresses), from a
    process the agent started (a server a command of its left running) whose folder is this chat's own (cwd or below).
    Its own page, out of its own files: opening it reaches nothing past the chat's walls, so it needn't be asked about."""
    import ipaddress
    import socket
    try:
        u = urlsplit(url if "://" in url else "http://" + url)
        host, port = (u.hostname or "").strip("[]").lower(), u.port or (443 if u.scheme == "https" else 80)
        if host != "localhost":
            ip = ipaddress.ip_address(host)
            mine = {"127.0.0.1", "::1"}
            try:
                mine |= {ai[4][0] for ai in socket.getaddrinfo(socket.gethostname(), None)}
            except OSError:
                pass
            from harness.prompts import tailnet_ip
            if not (ip.is_loopback or str(ip) in mine or str(ip) == (tailnet_ip() or "")):
                return False
        inodes = set()
        for f in ("/proc/net/tcp", "/proc/net/tcp6"):
            try:
                for line in open(f).read().splitlines()[1:]:
                    c = line.split()
                    if c[3] == "0A" and int(c[1].rsplit(":", 1)[1], 16) == port:     # 0A: listening
                        inodes.add(c[9])
            except OSError:
                pass
        if not inodes:
            return False
        root, me = os.path.realpath(cwd), os.getpid()
        for d in os.listdir("/proc"):
            if not d.isdigit():
                continue
            try:
                socks = {os.readlink(f"/proc/{d}/fd/{fd}") for fd in os.listdir(f"/proc/{d}/fd")}
            except OSError:
                continue
            if not any(f"socket:[{i}]" in socks for i in inodes):
                continue
            try:
                here = os.path.realpath(os.readlink(f"/proc/{d}/cwd"))
            except OSError:
                return False
            if here != root and not here.startswith(root + "/"):
                return False
            pid = int(d)
            for _ in range(64):                                  # the agent started it: its process is an ancestor
                if pid == me:
                    return True
                if pid <= 1:
                    return False
                pid = int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[1])
            return False
    except (ValueError, OSError):
        return False
    return False


def risky(tool, inp: dict, cwd: str, sandboxed: bool = False, _depth: int = 0) -> str:
    """Why auto mode should still ask about this call, or "" when it may just run. What a command runs inside $(...),
    backticks or `bash -c` is checked too, so a risky step can't hide in one."""
    if tool.name == "Browser" and inp.get("action") == "steps":     # a batch: as risky as its riskiest step
        return next((w for st in inp.get("steps") or [] if isinstance(st, dict)
                     for w in [risky(tool, st, cwd, sandboxed, _depth + 1)] if w), "")
    if tool.name == "Bash":
        cmd = inp.get("command", "")
        if inp.get("workdir") and _depth == 0:
            if _outside(inp["workdir"], cwd, sandboxed):
                return "runs in a folder outside the project"
            cwd = os.path.join(cwd, os.path.expanduser(inp["workdir"]))     # its relative paths are read from there
        if _depth < 4:
            for inner in _substitutions(cmd):
                why = risky(tool, {"command": inner}, cwd, sandboxed, _depth + 1)
                if why:
                    return why
        if re.search(r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+|xargs\s+(-\S+\s+)*)?['\"]?((ba|z|da|k)?sh|python[\d.]*|node|perl|ruby|php|deno|bun)\b(?![-.\w])(?!\s+(-[a-zA-Z]*[ceEmp]\b|--eval\b|--command\b))", cmd):
            # piped into an interpreter that runs what it reads; `python3 -c "..."`, `node -e`, `python3 -m json.tool`
            # run their own script and only read the download as data
            return "runs a script straight from the internet"
        ps = parts(cmd) or [_words(p) for p in re.split(r"\|\||&&|[;|&\n]", cmd)]
        allexport = re.search(r"\bset\s+(-\w*a|-o\s+allexport)\b", cmd)
        for p in ps:                             # a git setting exported for the rest of the line: `export GIT_SSH_COMMAND=x && git fetch`,
            q = [a.lstrip("({") for a in p if a not in ("(", "{")]   # also in a subshell or a { } group, behind `command`/`builtin`,
            while q and q[0] in ("command", "builtin"):              # or a bare assignment after `set -a`
                q = q[1:]
            if not q:
                continue
            exp = os.path.basename(q[0]) in ("export", "declare", "typeset", "readonly", "local") and any(re.match(r"GIT_\w+=", a) for a in q[1:])
            bare = allexport and all(re.fullmatch(r"[A-Za-z_]\w*=.*", a) for a in q) and any(a.startswith("GIT_") for a in q)
            if exp or bare:
                return "exports git settings, which can make git run a program"
        for p in ps:
            w = _plain(p)
            if not w:
                continue
            name = os.path.basename(w[0])
            for pat, why in _RISKY_CMD:
                if pat.match(name):
                    return f"`{name}` {why}"
            _GITCFG = (r"(remote|url|branch|include|includeif|credential)\.|core\.(sshcommand|hookspath|fsmonitor|pager|editor|gitproxy|"
                       r"worktree|askpass)|diff\.(external|.*\.textconv|.*\.command)|(merge|diff)tool\.|sequence\.editor|filter\.|alias\.")
            lead = list(itertools.takewhile(lambda a: re.fullmatch(r"[A-Za-z_]\w*=.*", a) or os.path.basename(a) in _WRAPPERS
                                            or a.startswith("-"), p))
            if any(re.match(r"GIT_\w+=", a) for a in lead) or name == "git" and any(re.match(r"GIT_\w+=", a) for a in p):
                # git settings from the environment (any of them: several make git run a program), in front of any command,
                # since it may run git (`GIT_PAGER=x sh -c 'git log'`), or anywhere in a git command
                return "sets git settings from the environment, which can make git run a program"
            if name == "git" and any(a.startswith("--exec-path") for a in p):
                return "`git --exec-path` makes git run its helpers from another folder"
            if name == "git" and any(re.match(r"--(git-dir|work-tree)(=|$)", a) for a in p):
                return "git pointed at another repository, whose settings can make it run a program"
            if name == "git" and any(a == "-c" and i + 1 < len(p) and re.match(_GITCFG, p[i + 1], re.I) or a.startswith("--config-env")
                                     for i, a in enumerate(p)):          # the raw words: -c is cut from w as a global option
                return "`git -c` sets something that sends data or runs a program"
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
                if sub == "tag" and any(a in ("-d", "--delete") for a in w[2:]):
                    return "`git tag -d` deletes a tag"
                if sub == "remote" and len(w) > 2 and w[2] in ("add", "set-url", "rename", "remove", "rm", "set-head", "set-branches"):
                    return "`git remote` changes where git pushes and pulls"
                if sub == "config" and any(re.match(_GITCFG, a, re.I) for a in w[2:]):
                    return "`git config` changes where git sends things, or what it runs"
                if sub == "worktree" and "remove" in w and any(a in ("-f", "--force") for a in w):
                    return "`git worktree remove --force` throws away a worktree's uncommitted changes"
                if sub == "stash" and any(a in ("drop", "clear") for a in w[2:]):
                    return "`git stash drop` deletes saved work"
            if name in ("rm", "rmdir", "shred", "unlink"):
                if any(_outside(a, cwd, sandboxed, follow=name == "shred") for a in w[1:] if not a.startswith("-")):
                    return f"`{name}` deletes something outside the project"
                if not sandboxed and any("$" in a or "`" in a for a in w[1:] if not a.startswith("-")):
                    return f"`{name}` deletes a path only known when it runs"
                if name == "rm" and not sandboxed and any(re.fullmatch(r"-[a-zA-Z]*[rR][a-zA-Z]*|--recursive", a) for a in w[1:]) \
                        and any(a in ("*", ".", "./") for a in w[1:]):
                    return "`rm -r` deletes everything here"
            args = [a for a in w[1:] if not a.startswith("-")]
            if name in ("mv", "cp", "ln", "install", "rsync", "chmod", "chown", "chgrp") and not sandboxed \
                    and any("$" in a or "`" in a for a in w[1:]):
                return f"`{name}` works on a path only known when it runs"
            if name in ("chmod", "chown", "chgrp") and any(_outside(a, cwd, sandboxed) for a in args[1:]) \
                    or name == "mv" and (any(_outside(a, cwd, sandboxed, follow=False) for a in args[:-1]) or args and _outside(args[-1], cwd, sandboxed)):      # a source moved out is gone from there
                return f"`{name}` changes something outside the project"
            if name in ("cp", "ln", "install", "rsync") and args:
                dest = [w[i + 1] for i, a in enumerate(w[:-1]) if a in ("-t", "--target-directory")
                        or re.fullmatch(r"-[a-zA-Z]*t", a)] or \
                       [a[2:] for a in w if re.fullmatch(r"-t.+", a)] or \
                       [a.split("=", 1)[1] for a in w if a.startswith("--target-directory=")] or args[-1:]
                if any(_outside(d, cwd, sandboxed) for d in dest):
                    return f"`{name}` writes outside the project"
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
    if tool.name == "WebFetch" and private_url(inp.get("url", "")):
        return "fetches from this machine or the local network"
    if tool.name == "Desktop" and inp.get("action") != "screenshot":
        return "uses your mouse and keyboard on your whole desktop"
    if tool.name == "Browser" and inp.get("action") in ("read", "history", "bookmarks", "tabs"):
        return "reads your own Chrome (your tabs, history or bookmarks)"
    if tool.name == "Browser" and inp.get("action") == "downloads":
        return "downloads a file with your own Chrome" if inp.get("url") else "reads your own Chrome's downloads"
    if tool.name == "Browser" and inp.get("action") == "open" and not _file_open(inp) and private_url(inp.get("url", "") if "://" in inp.get("url", "") else "http://" + inp.get("url", "")) \
            and not own_server(inp.get("url", ""), cwd):
        return "opens a page on this machine or the local network"
    if tool.kind == "edit" or tool.name in EDIT_TOOLS:
        if any(_outside(p, cwd, sandboxed) for p in _paths(tool.name, inp) if p):
            return "edits a file outside the project"
    if tool.name == "Worktree" and inp.get("action") == "remove" and inp.get("force"):
        return "throws away a worktree's uncommitted changes"
    return ""


# ---------- never, in any mode: commands that wreck the machine ----------
# Bypass and sandbox included: these are refused outright, whatever the mode or a rule says; the user can still run one
# in a terminal of their own. Read from the raw text, so quotes, `bash -c "..."`, $(...) and sudo don't hide them.
_HOME = os.path.expanduser("~")
_VITAL = {"/", _HOME, os.path.dirname(_HOME) or "/home", os.path.join(_HOME, ".basalt")} | {
    "/" + d for d in ("bin", "boot", "dev", "etc", "lib", "lib32", "lib64", "opt", "proc", "root", "run", "sbin", "srv",
                      "sys", "usr", "var", "snap", "mnt", "media")}
_PREFIX = {"sudo", "doas", "env", "nice", "ionice", "nohup", "time", "command", "exec", "xargs", "eval", "bash", "sh", "zsh",
           "dash", "-c", "builtin", "timeout", "stdbuf", "setsid"}
_DISK = re.compile(r"/dev/(sd[a-z]|nvme\d|vd[a-z]|hd[a-z]|xvd[a-z]|mmcblk\d|disk\d|md\d|dm-\d|mapper/)")
_FORK = re.compile(r"(\w+|:)\s*\(\s*\)\s*\{[^}]*\1\s*\|\s*\1\s*&")


def _vital(arg: str) -> bool:
    """A path whose loss wrecks the machine or everything of the user's: /, the home folder, a system folder, Basalt's
    data (models, chats), or a glob of any of them."""
    a = arg.strip()
    if a in ("$HOME", "${HOME}", "~") or re.fullmatch(r"(\$HOME|\$\{HOME\}|~)/?\*?", a):
        return True
    a = re.sub(r"^(\$HOME|\$\{HOME\})", _HOME, os.path.expanduser(a))
    if not a.startswith("/"):
        return False
    a = re.sub(r"(/\*|/\.\*|/)+$", "", a) or "/"
    return os.path.normpath(a) in _VITAL


def catastrophic(command: str) -> str:
    """Why this command line would wreck the machine, or "" when it wouldn't (as far as its text shows)."""
    if _FORK.search(command):
        return "a fork bomb"
    if re.search(r">\s*" + _DISK.pattern, command):
        return "writes over a whole disk"
    flat = re.sub(r"['\"]", " ", re.sub(r"\$\(|[`(){}]", " ; ", command))   # what's inside $(…), `…`, (…) runs too
    for seg in re.split(r"[;&|\n]+", flat):
        w = seg.split()
        while w and (w[0] in _PREFIX or re.fullmatch(r"\w+=\S*", w[0]) or (w[0].startswith("-") and len(w) > 1 and w[1:2] and w[0] in ("-n", "-u", "-E", "-H"))):
            w = w[1:]
        if not w:
            continue
        name, args = os.path.basename(w[0]), w[1:]
        flags = "".join(x[1:] for x in args if re.fullmatch(r"-[a-zA-Z]+", x))
        targets = [x for x in args if not x.startswith("-")]
        recursive = "r" in flags.lower() or "--recursive" in args
        if name == "rm" and ("--no-preserve-root" in args or (recursive and any(_vital(t) for t in targets))):
            return "deletes everything under " + next((t for t in targets if _vital(t)), "/")
        if name in ("chmod", "chown", "chgrp") and recursive and any(_vital(t) for t in targets):
            return f"changes the permissions of everything under {next(t for t in targets if _vital(t))}"
        if name == "find" and targets and _vital(targets[0]) and ("-delete" in args or "-exec" in args and "rm" in args):
            return f"deletes everything under {targets[0]}"
        if name == "mv" and any(_vital(t) for t in targets[:-1] or targets):
            return f"moves {next(t for t in targets if _vital(t))} away"
        if re.fullmatch(r"mkfs(\..*)?|wipefs|mke2fs|mkswap", name):
            return "formats a disk"
        if name in ("dd", "shred") and any(_DISK.search(x) for x in args):
            return "writes over a whole disk"
        if name in ("fdisk", "sfdisk", "parted", "gdisk", "sgdisk") and not any(x in ("-l", "--list", "print") for x in args):
            return "changes a disk's partitions"
    return ""


NEVER = "never allowed, in any mode: this {why}. If the user truly wants it, they run it themselves in a terminal"

# a file of this machine sent out to the web: asked first in every mode, Bypass included. A chat that wanted a link to a
# picture once put the user's upload on four public file-sharing sites without asking (curl -F file=@... to 0x0.st,
# catbox, ...): what goes there is public and stays.
_UP_FLAGS = {"-F", "--form", "--form-string", "-T", "--upload-file", "--post-file", "--body-file"}
_UP_DATA = ("-d", "--data", "--data-binary", "--data-raw", "--data-urlencode", "--json")


def _near(url: str) -> bool:
    """This machine or the local network, by name or address; a name that doesn't resolve counts as the web here."""
    import ipaddress
    import socket
    host = (urlsplit(url).hostname or "").strip("[]").lower()
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa", ".ts.net")):
        return True
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(host, None)}
    except (OSError, UnicodeError):
        return False
    return bool(addrs) and all(not ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs)


def upload_out(command: str) -> str:
    """Why this command sends a local file to a host outside this machine and the local network, or ""."""
    w = _words(command or "")
    if not any(os.path.basename(x) in ("curl", "wget", "http", "https", "xh") for x in w):
        return ""
    sends = False
    for i, x in enumerate(w):
        nxt = w[i + 1] if i + 1 < len(w) else ""
        if x in _UP_FLAGS or any(x.startswith(f + "=") for f in _UP_FLAGS if f.startswith("--")):
            val = x.split("=", 1)[1] if x.startswith("--") and "=" in x else nxt
            if x in ("-F", "--form") or x.startswith("--form="):
                sends = sends or "@" in val or "<" in val
            elif x != "--form-string":
                sends = True
        elif x in _UP_DATA or x.startswith(tuple(d + "=" for d in _UP_DATA if d.startswith("--"))):
            val = x.split("=", 1)[1] if x.startswith("--") and "=" in x else nxt
            sends = sends or val.startswith("@")
        elif re.fullmatch(r"-[a-zA-Z]+", x) and len(x) > 2:  # short flags run together: -sT, -sF ..., -sd @x
            if "T" in x[1:-1] or x.endswith("T"):
                sends = True
            elif x.endswith("F"):
                sends = sends or "@" in nxt or "<" in nxt
            elif x.endswith("d"):
                sends = sends or nxt.startswith("@")
        elif x.startswith("-F") and len(x) > 2:            # -Ffile=@x
            sends = sends or "@" in x or "<" in x
        elif x.startswith(("-d@", "-T")) and len(x) > 2:
            sends = True
        elif re.match(r"^[\w.-]+(:?=@|@)[^\s]", x) and os.path.basename(w[0]) in ("http", "https", "xh"):
            sends = True                                    # httpie: field@file, field=@file
    if not sends:
        return ""
    urls = re.findall(r"https?://[^\s'\"]+", command)
    hosts = [u for u in urls if not _near(u)]
    if urls and not hosts:
        return ""                                           # only to this machine or the local network
    where = ", ".join(dict.fromkeys(urlsplit(u).hostname or u for u in hosts)) or "a host it names some other way"
    return (f"this sends a file from this machine to {where}. Anything put on the web like that may be public and stay "
            "there, so it is asked first in every mode")


def decide(mode: str, tool, inp: dict, cwd: str, sandboxed: bool = False, scratch: str = "", step: str = "everything",
           writable: list | tuple = (), own: list | tuple = ()) -> tuple[str, str]:
    """("allow" | "ask" | "deny", why). An "ask" with a why is auto mode's (the step looked risky), an ask rule's, or a
    step past the chat's access (OUTSIDE). scratch: the chat's own scratch folder; writable: every place it may write
    (scratch, its folders), which count as inside. step: its access (harness/access.py)."""
    from harness import access
    _own.scratch = os.path.realpath(scratch) if scratch else ""
    _own.writable = [os.path.realpath(w) for w in writable]
    access._cur.scratch = _own.scratch
    access._cur.own = [os.path.realpath(d) for d in own if d]
    if tool.name == "Bash" and (why := catastrophic(inp.get("command", ""))):
        return "deny", NEVER.format(why=why)
    if tool.name == "Bash" and (why := upload_out(inp.get("command", ""))):
        return ("deny" if normal(mode) == "plan" else "ask"), why
    try:
        if step != "everything" and (why := past_access(tool, inp, cwd, step, sandboxed)):
            if mode in ("bypass", "plan"):
                return "deny", (f"this chat's access doesn't allow it: {why}. Access is {access.LABEL[step]}; only the "
                                "user can change that (the access chip under the message box), so ask them if it's needed")
            return "ask", OUTSIDE + why
        return _decide(normal(mode), tool, inp, cwd, sandboxed)
    finally:
        _own.scratch = ""
        _own.writable = []
        access._cur.scratch = ""
        access._cur.own = []


OUTSIDE = "outside this chat's access: "


def _tilde(p: str) -> str:
    h = os.path.expanduser("~")
    return "~" + p[len(h):] if p == h or p.startswith(h + "/") else p


def normal(mode: str) -> str:
    """The four modes: plan, default (shown as Ask), auto, bypass. Accept edits, gone, reads as auto."""
    return "auto" if mode == "acceptEdits" else mode if mode in MODES else "default"


def past_access(tool, inp: dict, cwd: str, step: str, sandboxed: bool = False) -> str:
    """On the read and folders steps, what a call reaches past the access: a file tool writing outside the writable
    places or reading a hidden one (keys, tokens), or a command that says it must (outside: true), or one that writes
    outside by its words. "" when it stays within. Commands run walled in anyway: this only lets the user say yes."""
    from harness import access
    if tool.name == "Browser" and inp.get("action") == "steps":
        return next((w for st in inp.get("steps") or [] if isinstance(st, dict)
                     for w in [past_access(tool, st, cwd, step, sandboxed)] if w), "")
    if tool.name == "Desktop":                     # the whole screen is past any walls
        return "sees and uses your whole desktop" if inp.get("action") != "screenshot" else "sees your whole screen"
    where = "its folders" if step == "folders" else "its scratch folder"
    if tool.name == "Worktree" and inp.get("action") in ("create", "remove"):   # a checkout made or thrown away somewhere
        dest = inp.get("path") or os.path.join(os.path.dirname(os.path.realpath(cwd)), "worktree")
        if _outside(dest, cwd, False):            # git runs it outside the walls, so a sandbox's don't count
            return f"{'puts' if inp.get('action') == 'create' else 'removes'} a worktree at {_tilde(dest)}, outside {where}"
    url = inp.get("url", "") if tool.name in ("WebFetch", "Browser") and inp.get("action", "open") in ("open", "navigate", "", "downloads") else ""
    if tool.name == "Browser" and _file_open(inp):
        url = ""                                   # a file of the chat, shown walled off by the agent (the tool checks it is one)
    if url and private_url(url if "://" in url else "http://" + url) and not own_server(url, cwd):
        return "opens a page on this machine or the local network (its services sit outside the walls)"
    if sandboxed:
        return ""                                  # the sandbox's own walls hold its files
    if tool.name == "Bash":
        if inp.get("outside"):
            return f"the command needs to reach past {where} (outside: true)"
        why = risky(tool, inp, cwd)
        return f"{why[:why.index(' outside')]} outside {where}" if " outside the project" in why else ""
    ps = [p for p in _paths(tool.name, inp) if p]
    if tool.kind in ("read", "meta"):
        hit = next((p for p in ps if access.secret(os.path.join(cwd, os.path.expanduser(p)))), "")
        return f"reads {_tilde(hit)}, a hidden file (keys, tokens, browser data)" if hit else ""
    if tool.kind == "edit" or tool.name in EDIT_TOOLS:
        hit = next((p for p in ps if _outside(p, cwd, False)), "")
        if hit:
            return f"writes {_tilde(hit)}, outside {where}"
        hit = next((p for p in ps if access.git_guarded(os.path.join(cwd, os.path.expanduser(p)))), "")
        return f"changes {_tilde(hit)}, git's settings or hooks (git runs them outside the walls)" if hit else ""
    return ""


def _decide(mode: str, tool, inp: dict, cwd: str, sandboxed: bool = False) -> tuple[str, str]:
    kind, r = rule_verdict(tool, inp, cwd)
    if kind == "deny":
        return "deny", f"a permission rule denies this: {r}"
    if kind == "ask" and not (mode == "plan" and tool.kind not in ("read", "meta")):   # plan mode refuses those anyway
        return "ask", f"{RULE_ASKS}{r}"
    if tool.kind in ("read", "meta"):
        return "allow", ""
    # a public web page opens like a search reads: no ask (a rule that asks or denies a site still does, above); one on
    # this machine or the local network still asks, below (risky(): it can reach local services)
    if tool.name == "WebFetch" and mode != "plan" and inp.get("url") and not private_url(inp.get("url", "")):
        return "allow", ""
    if mode == "plan":
        if tool.name == "Bash" and (ps := parts(inp.get("command", ""))) and all(_safe(p) for p in ps):
            return "allow", ""                          # a read-only command reads: plan mode is for reading
        return "deny", ("plan mode: only reading until the plan is approved (present it with ExitPlanMode); read-only "
                        "commands (git log/status/diff/show, ls, cat, grep, …) run, others wait for the plan")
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


RULE_ASKS = "a permission rule asks first: "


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
