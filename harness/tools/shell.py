"""Shell commands. Every command writes to a log in the session's folder and is tailed from there, so its output streams
live to the watchers, and a command that outlives its timeout simply carries on as a background process instead of
being killed. Background processes are read with BashOutput, stopped with KillShell, and when one ends on its own the
agent is told (and woken if idle). The working folder a `cd` leaves carries over to the next command."""
from __future__ import annotations

import concurrent.futures
import os
import re
import secrets
import signal
import subprocess
import threading
import time

from harness.tools.base import Context, Result, Tool, ToolError, schema

ENV = {"PAGER": "cat", "GIT_PAGER": "cat", "TERM": "dumb", "NO_COLOR": "1", "CLICOLOR": "0", "GIT_EDITOR": "true",
       "GIT_TERMINAL_PROMPT": "0", "DEBIAN_FRONTEND": "noninteractive", "BASALT_AGENT": "1", "AGENT": "1",
       "PIP_NO_INPUT": "1", "npm_config_yes": "true"}
TAIL = 4000                         # characters of a finished background process's output in the notice


TAG = "BASALT_AGENT_TASK"           # in every command's environment, with its id: what it starts carries it too


def _script(command: str, tag: str, cwd_file: str, rc_file: str, exit_file: str = "") -> str:
    """The command, then: note the folder it left; and if it left processes running (`cmd &`, `nohup`, `setsid`: they
    keep the tag), write its exit code where the agent looks and stay until they end. In a sandbox that keeps them
    alive (the sandbox closes when this shell ends); everywhere it keeps them in a task the user sees and can stop."""
    return (f"{command}\n__basalt_rc=$?\n{{ pwd > {cwd_file}; }} 2>/dev/null\n"
            "__basalt_left() { local d v e; for d in /proc/[0-9]*; do [[ ${d#/proc/} == @($$|1) ]] && continue\n"
            "  mapfile -d '' -t e 2>/dev/null < \"$d/environ\" || continue\n"
            f"  for v in \"${{e[@]}}\"; do [[ $v == {TAG}={tag} ]] && return 0; done; done; return 1; }}\n"
            f"if __basalt_left; then echo $__basalt_rc > {rc_file}; while __basalt_left; do sleep 2; done; fi\n"
            + (f"echo $__basalt_rc > {exit_file} 2>/dev/null\n" if exit_file else "") +   # read by an agent that adopted it
            "exit $__basalt_rc\n")


def _ours(ctx: Context) -> set[int]:
    """The pids of every chat's walled commands still running: the servers they listen with stay reachable to them."""
    m = getattr(ctx.agent, "m", None)
    out = set()
    for a in list(getattr(m, "agents", {}).values()) if m else [ctx.agent]:
        for item in list(a.procs.items.values()) + list(a.procs.fg.values()):
            if item.get("p") is not None and item["p"].poll() is None:
                out.add(item["p"].pid)
    return out


def _argv(ctx: Context, command: str, tag: str, cwd_file: str, rc_file: str, cwd: str, exit_file: str = "") -> list[str]:
    from harness import access
    if ctx.sandbox:              # the files are written from inside: their folder is mounted there, where the command sees it
        at = lambda f: f"/run/agent/{os.path.basename(f)}" if f else ""
        return ctx.sandbox.wrap(access.jailed(["bash", "-c", _script(command, tag, at(cwd_file), at(rc_file), at(exit_file))], _ours(ctx)),
                                cwd, binds=[(os.path.dirname(cwd_file), "/run/agent")])
    walls = ctx.agent.walls if ctx.agent and not ctx.unwalled else None
    if walls:                    # the Read and Folders steps: all read-only but the chat's writable places (harness/access.py)
        return walls.wrap(access.jailed(["bash", "-c", _script(command, tag, cwd_file, rc_file, exit_file)], _ours(ctx)), cwd,
                          binds=[os.path.dirname(cwd_file)])
    if ctx.agent and not ctx.unwalled and getattr(ctx.agent, "access", ("everything",))[0] in ("read", "folders"):
        raise ToolError("this chat's commands run inside walls, and bubblewrap (bwrap), which makes them, isn't installed: "
                        "tell the user (sudo apt install bubblewrap), or ask them to switch the chat to Everything")
    return ["bash", "-c", _script(command, tag, cwd_file, rc_file, exit_file)]


# what a walled or sandboxed command doesn't get from the agent's own environment: the keys to this desktop's agents and
# session (ssh, gpg, the session bus, the display) and the Basalt server's own settings
_PRIVATE_ENV = ("SSH_AUTH_SOCK", "SSH_AGENT_PID", "GPG_AGENT_INFO", "DBUS_SESSION_BUS_ADDRESS", "XAUTHORITY", "DISPLAY",
                "WAYLAND_DISPLAY", "BASALT_URL", "BASALT_PORT", "BASALT_CONFIG", "BASALT_HOME")


_SECRETISH = re.compile(r"TOKEN|SECRET|PASSW|_KEY$|^KEY$|API_?KEY|CREDENTIAL|^AWS_|^AZURE_|^GOOGLE_APPLICATION|^GH_|^HF_", re.I)


def _short(command: str) -> str:
    one = " ".join(command.split())
    return one if len(one) <= 60 else one[:57] + "…"


def _env(ctx) -> dict:
    walled = bool(ctx.sandbox) or bool(ctx.agent and not ctx.unwalled and getattr(ctx.agent, "access", ("everything",))[0] in ("read", "folders"))
    return {k: v for k, v in os.environ.items() if not (walled and (k in _PRIVATE_ENV or _SECRETISH.search(k)))}


def _start_time(pid: int) -> str:
    """When a process started (clock ticks since boot): with its pid, says it is the same process and not a reused pid."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return ""


class Adopted:
    """A background command an earlier run of the agent started, taken over after a restart: not this process's child,
    so it is watched through /proc, and its exit code read from the file its shell writes as it ends."""

    def __init__(self, pid: int, start: str, exit_file: str):
        self.pid, self.start, self.exit_file = pid, start, exit_file
        self.returncode = None

    def poll(self):
        if self.returncode is None and _start_time(self.pid) != self.start:
            try:
                self.returncode = int(open(self.exit_file).read().strip())
            except (OSError, ValueError):
                self.returncode = -9 if not os.path.exists(self.exit_file) else 0
        return self.returncode

    def wait(self, timeout=None):
        end = None if timeout is None else time.time() + timeout
        while self.poll() is None:
            if end is not None and time.time() > end:
                raise subprocess.TimeoutExpired("adopted", timeout)
            time.sleep(0.5)
        return self.returncode


REGISTRY_LOCK = threading.Lock()


def _registry():
    from harness.store import HOME
    return HOME / "procs.json"


def registry_load() -> dict:
    try:
        import json
        return json.loads(_registry().read_text())
    except (OSError, ValueError):
        return {}


def _registry_put(item: dict | None, drop: str = ""):
    """The background commands still running, kept on disk so the next run of the agent can adopt them."""
    import json
    with REGISTRY_LOCK:
        reg = registry_load()
        if drop:
            reg.pop(drop, None)
        if item is not None:
            reg[item["id"]] = {"pid": item["p"].pid, "start": item.get("start") or _start_time(item["p"].pid),
                               "log": str(item["log"]), "cwd_file": item["cwd_file"], "rc_file": item["rc_file"],
                               "exit_file": item.get("exit_file", ""), "command": item["command"],
                               "description": item["description"], "started": item["started"], "seq": item["seq"],
                               "session": item["session"].id, "sandbox": bool(item["sandbox"]), "read": item["read"],
                               "keep_cwd": item["keep_cwd"]}
        tmp = _registry().with_suffix(".tmp")
        tmp.write_text(json.dumps(reg))
        tmp.replace(_registry())


def _tagged(tag: str) -> list[int]:
    """The processes a command started that are still running, wherever they went (their own session, nohup)."""
    want, out = f"{TAG}={tag}".encode(), []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/environ", "rb") as f:
                    if want in f.read().split(b"\0"):
                        out.append(int(d))
            except OSError:
                pass
    return out


def _cmdline(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
    except OSError:
        return ""


# Every command starts from this one thread, which lives as long as the agent. bwrap's --die-with-parent asks the kernel to
# kill the sandbox when the THREAD that started it ends (PR_SET_PDEATHSIG follows the thread, not the process), and a
# turn's own thread ends with the turn: a background server died a second after the reply that started it.
_SPAWN = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="agent-spawn")


def _popen(*args, **kw) -> subprocess.Popen:
    return _SPAWN.submit(subprocess.Popen, *args, **kw).result()


def _kill(p: subprocess.Popen, tag: str = ""):
    """Stop a command: its process group, and what it started that left the group (found by its tag)."""
    def signal_all(sig):
        try:
            os.killpg(p.pid, sig)
        except ProcessLookupError:
            pass
        for pid in _tagged(tag) if tag else ():
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
    signal_all(signal.SIGTERM)
    try:
        p.wait(3)
    except subprocess.TimeoutExpired:
        pass
    if p.poll() is None or (tag and _tagged(tag)):
        signal_all(signal.SIGKILL)


def _meminfo() -> dict:
    out = {}
    try:
        for line in open("/proc/meminfo"):
            k, v = line.split(":", 1)
            out[k] = int(v.split()[0]) * 1024
    except (OSError, ValueError):
        pass
    return out


def _rss(pids) -> int:
    n = 0
    for pid in pids:
        try:
            for line in open(f"/proc/{pid}/status"):
                if line.startswith("VmRSS:"):
                    n += int(line.split()[1]) * 1024
                    break
        except (OSError, ValueError):
            pass
    return n


def memory_note(procs=None) -> str:
    """A word on memory for a command's result, only when it runs low: the model server shares this machine's RAM and
    stops a request under 1 GiB free, so the agent should know before it starts the next heavy job, not after."""
    m = _meminfo()
    free = m.get("MemAvailable")
    if free is None or free >= 6 * 2 ** 30:
        return ""
    gb = lambda n: f"{n / 2 ** 30:.1f} GB"
    note = f"[memory: {gb(free)} free of {gb(m.get('MemTotal', 0))}"
    swap = m.get("SwapTotal", 0) - m.get("SwapFree", 0)
    if swap > 2 ** 30:
        note += f", {gb(swap)} in swap"
    note += ". The model server you run on shares it and stops your requests below 1 GB free."
    heavy = []
    for item in (procs.running() if procs else []):
        r = _rss(_tagged(item["id"]))
        if r > 512 * 2 ** 20:
            heavy.append(f"{item['id']} {gb(r)}")
    if heavy:
        note += " Your background tasks use: " + ", ".join(heavy) + "."
    note += (" Run memory-heavy jobs one at a time and stop ones you no longer need.]" if free < 3 * 2 ** 30 else
             " Avoid starting several memory-heavy jobs at once.]")
    return note


def _exit_text(rc: int | None) -> str:
    if rc is None:
        return "running"
    if rc < 0:
        try:
            return f"killed by {signal.Signals(-rc).name}"
        except ValueError:
            return f"killed by signal {-rc}"
    return f"exit code {rc}"


class Bash(Tool):
    name = "Bash"
    kind = "exec"
    description = """Run a bash command. It runs in the working folder (or workdir), and the folder a `cd` leaves you
in carries over to the next command. stdout and stderr come back together when it ends. timeout is in seconds
(default 120, at most 600): a command still running then is NOT killed but moves to the background, where it keeps
going; you are told when it finishes. For servers, watchers and long builds set run_in_background from the start:
you get an id at once; BashOutput reads its output, KillShell stops it, and you are told when it ends (no need to poll
or sleep; use Wait to wait for it). Every call costs a whole step of yours, so put quick lookups you want together
into ONE command, joined with ; or && (say `ls src; git status -s; node -v`), and keep each part's output short
(head, tail, wc -l, grep -c). A file you will change still needs Read before Edit, and prefer Read, Grep, Glob and Edit
over cat, grep, find and sed. Nothing is
interactive: no stdin, so pass -y and similar flags and never open an editor or pager. Slow independent commands
(builds, tests, downloads) can be several Bash calls in one reply; they run at the same time. Quote paths with spaces. In a sandbox,
/tmp is scratch: it lasts between commands, but what sits there a week untouched is cleared, so keep anything worth
keeping under /sandbox. A port already in use belongs to another chat or to the user: pick another port. If a
command's result says nothing was kept running, nothing it started is still running. Commands run within this chat's
access: outside the folders it may write, files are read-only ("Read-only file system"). When one truly has to write
there, set outside: true and the user is asked; don't look for ways around it."""
    schema = schema({"command": {"type": "string"},
                     "description": {"type": "string", "description": "What it does, in 5-10 words"},
                     "timeout": {"type": "integer", "description": "Seconds before it moves to the background (default 120, at most 600)"},
                     "workdir": {"type": "string", "description": "Run it in this folder instead of the working folder"},
                     "run_in_background": {"type": "boolean"},
                     "outside": {"type": "boolean", "description": "It must write past this chat's access (asks the user)"}}, ["command"])

    def summary(self, inp):
        return inp.get("command", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        command = inp["command"]
        cwd = ctx.cwd
        if inp.get("workdir"):
            d = ctx.path(inp["workdir"])
            if not d.is_dir():
                raise ToolError(f"no folder {ctx.shown(d)}")
            cwd = str(d)
        procs = ctx.agent.procs
        item = procs.spawn(ctx, command, inp.get("description") or "", cwd, keep_cwd=not inp.get("workdir"))
        if inp.get("run_in_background"):
            procs.background(ctx, item)
            mem = memory_note(procs)
            return Result(f"Started in the background as {item['id']} (pid {item['p'].pid}). Its output: BashOutput "
                          f"{item['id']}; you will be told when it ends." + (f"\n{mem}" if mem else ""), display={"background": item["id"]})
        timeout = min(max(int(inp.get("timeout") or 120), 1), 600)
        start, pos = time.time(), 0
        while True:
            pos = self._pump(ctx, item, pos)
            if item["p"].poll() is not None:
                pos = self._pump(ctx, item, pos)
                break
            if os.path.exists(item["rc_file"]):           # it ended, and left processes running
                time.sleep(0.05)
                pos = self._pump(ctx, item, pos)
                item["read"] = pos
                try:
                    rc = int(open(item["rc_file"]).read().strip() or 0)
                except (OSError, ValueError):
                    rc = 0
                cd = procs.carry_cwd(item)
                left = [c for c in (_cmdline(x) for x in _tagged(item["id"])) if c and c != "sleep 2" and not c.startswith(("bash -c", "bwrap "))]
                procs.background(ctx, item)
                head = self._text(item) + (f"\n{cd}" if cd else "")
                names = "; ".join(c[:120] for c in left[:4]) or "something it started"
                return Result(f"{head}\n[The command finished ({_exit_text(rc)}) but left this running: {names}. It is "
                              f"kept alive as background task {item['id']}, still running, and the user sees it with their "
                              f"background tasks. KillShell {item['id']} stops it; you will be told if it ends. Don't start "
                              "it again.]",
                              display={"background": item["id"], "exit": rc, "seconds": round(time.time() - start, 1)})
            if ctx.cancelled.is_set():
                _kill(item["p"], item["id"])
                self._pump(ctx, item, pos)
                cd = procs.finish(item, quiet=True)
                return Result(self._text(item) + (f"\n{cd}" if cd else "") + "\n[stopped by the user]", is_error=True,
                              display={"stopped": "user", "seconds": round(time.time() - start, 1)})
            steer = getattr(ctx.agent, "steering", None)
            if steer is not None and steer.is_set():     # the user steered: their message goes in now, the command goes on
                item["read"] = pos
                procs.background(ctx, item)
                head = self._text(item)
                return Result(f"{head}\n[the user steered while this ran, so it was moved to the background as {item['id']} "
                              f"and is still running; BashOutput {item['id']} reads what it prints next, KillShell stops "
                              "it, and you will be told when it ends. Read the user's message that follows first.]",
                              display={"background": item["id"], "seconds": round(time.time() - start, 1)})
            if time.time() - start > timeout:
                item["read"] = pos
                procs.background(ctx, item)
                head = self._text(item)
                return Result(f"{head}\n[still running after {timeout} s: moved to the background as {item['id']} "
                              f"(pid {item['p'].pid}); BashOutput {item['id']} reads what it prints next, KillShell "
                              "stops it, and you will be told when it ends. Don't start another copy.]",
                              display={"background": item["id"], "seconds": timeout})
            time.sleep(0.1)
        rc = item["p"].wait()
        cd = procs.finish(item, quiet=True)
        text = self._text(item)
        if getattr(ctx.agent, "sandbox", None) and re.search(r"kill(ing)? pid 1 failed|kill: \(1\)", text):
            text += ("\n[pid 1 here is this command's sandbox, whose command line holds your command, so pkill -f matched "
                     "it. Each command runs in its own sandbox and sees only its own processes. Something you started "
                     "that kept running was kept as a background task: KillShell <its id> stops it. If no command said "
                     "it kept something running, nothing of yours is running, and what answers on that port belongs to "
                     "another chat or to the user.]")
        if rc:
            text += f"\n[{_exit_text(rc)}]"
        if cd:
            text = f"{text}\n{cd}" if text else cd
        mem = memory_note(procs)
        if mem:
            text = f"{text}\n{mem}" if text else mem
        return Result(ctx.spill(text or "(no output)") if text else f"(no output, {_exit_text(rc)})", is_error=False,
                      display={"exit": rc, "seconds": round(time.time() - start, 1)})

    @staticmethod
    def _pump(ctx, item, pos: int) -> int:
        try:
            with open(item["log"], "rb") as f:
                f.seek(pos)
                chunk = f.read()
        except OSError:
            return pos
        if chunk:
            ctx.live(chunk.decode("utf-8", "replace"))
        return pos + len(chunk)

    @staticmethod
    def _text(item) -> str:
        try:
            return item["log"].read_bytes().decode("utf-8", "replace").rstrip()
        except OSError:
            return ""


class Procs:
    """The commands of one agent: the one a Bash call waits on, and those left in the background."""

    def __init__(self, agent):
        self.agent = agent
        self.items: dict[str, dict] = {}
        self.fg: dict[str, dict] = {}       # commands a turn is waiting on: they end with the agent, unlike background ones
        self.lock = threading.Lock()

    def spawn(self, ctx: Context, command: str, description: str, cwd: str, keep_cwd: bool = True) -> dict:
        pid_ = "bg" + secrets.token_hex(3)
        out = ctx.session.dir / "output"
        out.mkdir(exist_ok=True)
        log = out / f"{pid_}.log"
        f = open(log, "wb")
        cwd_file, rc_file, exit_file = str(out / f".cwd-{pid_}"), str(out / f".rc-{pid_}"), str(out / f".exit-{pid_}")
        p = _popen(_argv(ctx, command, pid_, cwd_file, rc_file, cwd, exit_file), cwd=cwd if not ctx.sandbox else None, stdout=f,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
                             env={**_env(ctx), **ENV, TAG: pid_})
        f.close()
        self.fg[pid_] = item = {"id": pid_, "p": p, "log": log, "read": 0, "seq": None, "started": time.time(), "command": command, "description": description,
                "cwd_file": cwd_file, "rc_file": rc_file, "exit_file": exit_file, "keep_cwd": keep_cwd, "session": ctx.session,
                "sandbox": ctx.sandbox, "killed": False, "notified": False}
        return item

    def background(self, ctx: Context, item: dict):
        ev = ctx.session.add("proc", id=item["id"], command=item["command"], description=item["description"],
                             state="running", started=time.time(), pid=item["p"].pid)
        item["seq"] = ev["seq"]
        with self.lock:
            self.items[item["id"]] = item
            self.fg.pop(item["id"], None)
        _registry_put(item)
        threading.Thread(target=self._wait, args=(item,), daemon=True).start()

    def adopt(self, pid_: str, r: dict, session):
        """A background command from before a restart, still running: watched again as if it had never stopped."""
        from pathlib import Path
        item = {"id": pid_, "p": Adopted(r["pid"], r["start"], r.get("exit_file", "")), "log": Path(r["log"]), "read": r.get("read", 0),
                "seq": r["seq"], "started": r["started"], "command": r["command"], "description": r.get("description", ""),
                "cwd_file": r["cwd_file"], "rc_file": r["rc_file"], "exit_file": r.get("exit_file", ""), "start": r["start"],
                "keep_cwd": False, "session": session, "sandbox": r.get("sandbox"), "killed": False, "notified": False}
        with self.lock:
            self.items[pid_] = item
        threading.Thread(target=self._wait, args=(item,), daemon=True).start()

    def carry_cwd(self, item: dict) -> str:
        """The folder the command left its shell in becomes the working folder (once). A cd it may not keep comes back
        as a line for the command's own result (not a note in the conversation, which repeated for every command)."""
        try:
            new_cwd = open(item["cwd_file"]).read().strip()
            os.unlink(item["cwd_file"])
            if item["keep_cwd"] and new_cwd and not item["sandbox"] and os.path.isdir(new_cwd) and new_cwd != self.agent.cwd:
                # within the folder the session started in, a `cd` carries over; leaving it goes through Cd, which asks
                root = os.path.realpath(self.agent.session.meta.get("root") or self.agent.cwd)
                if os.path.commonpath([os.path.realpath(new_cwd), root]) == root:
                    self.agent.set_cwd(new_cwd)
                else:
                    return (f"[the command's cd to {new_cwd} was not kept: it is outside {root}, where this session "
                            "works; use the Cd tool to move there (it asks the user), or use absolute paths]")
        except OSError:
            pass
        return ""

    def finish(self, item: dict, quiet: bool):
        """The command ended: carry its working folder over, and record the end of a background one."""
        self.fg.pop(item["id"], None)
        cd = self.carry_cwd(item)
        try:
            os.unlink(item["rc_file"])
        except OSError:
            pass
        rc = item["p"].returncode
        if item["seq"] is not None:
            # who stopped it: someone here (kill), else a signal from outside the harness (a kill in a terminal, the
            # system); the session keeps it, so "who did it?" has an answer
            by = item.get("by") or ("something outside the harness" if rc is not None and rc < 0 else "")
            item["session"].update(item["seq"], state="exited", exit=rc, ended=time.time(), **({"by": by} if by else {}))
            _registry_put(None, drop=item["id"])
        try:
            os.unlink(item.get("exit_file") or "")
        except OSError:
            pass
        if not quiet and item["killed"] and item.get("by", "").startswith("you") and not item["notified"]:
            item["notified"] = True          # the user stopped it: the agent is told, so it never says it still runs
            self.agent.notify(f"Background process {item['id']} ({item['command'][:200]}) was stopped by {item['by']}"
                              f" at {time.strftime('%H:%M:%S')}. Don't start it again unless they ask.", kind="proc", ref=item["id"])
        if not quiet and not item["killed"] and not item["notified"]:
            item["notified"] = True
            data = item["log"].read_bytes()
            new = data[item["read"]:].decode("utf-8", "replace").rstrip()
            item["read"] = len(data)
            tail = new[-TAIL:]
            outside = " Nobody here stopped it (not the user from the page, not you): the signal came from outside the harness, a kill in a terminal or the system." if rc is not None and rc < 0 else ""
            self.agent.notify(f"Background process {item['id']} ({item['command'][:200]}) ended: {_exit_text(rc)}.{outside}"
                              + (f" Its last output:\n{tail}" if tail else " It printed nothing new.") + (f"\n{cd}" if cd else ""),
                              kind="proc", ref=item["id"])
        return cd

    def _wait(self, item):
        item["p"].wait()
        time.sleep(0.05)
        self.finish(item, quiet=False)

    def get(self, pid_: str) -> dict:
        item = self.items.get(pid_)
        if not item:
            raise ToolError(f"no background process {pid_}; there are: {', '.join(self.items) or 'none'}")
        return item

    def running(self) -> list[dict]:
        return [i for i in self.items.values() if i["p"].poll() is None]

    def output(self, pid_: str, ctx: Context, filter_: str = "") -> Result:
        item = self.get(pid_)
        data = item["log"].read_bytes()
        new = data[item["read"]:].decode("utf-8", "replace")
        item["read"] = len(data)
        rc = item["p"].poll()
        if rc is not None:
            item["notified"] = True          # it has been seen: no notice of its end after this
        if filter_:
            import re
            try:
                rx = re.compile(filter_)
            except re.error as e:
                raise ToolError(f"bad filter: {e}")
            new = "\n".join(l for l in new.splitlines() if rx.search(l))
        state = "still running" if rc is None else _exit_text(rc)
        return Result(f"[{pid_}: {state}]\n" + (ctx.spill(new.rstrip()) or "(no new output)"),
                      display={"background": pid_, "state": state})

    def kill(self, pid_: str, by: str = "") -> Result:
        """by: who stopped it ("you, from the Background list on an iPhone", "the agent"), kept with it and told."""
        item = self.get(pid_)
        if item["p"].poll() is None:
            item["killed"] = True
            item["by"] = by
            _kill(item["p"], item["id"])
            return Result(f"Stopped {pid_} ({_short(item['command'])})." + self._left(pid_))
        return Result(f"{pid_} ({_short(item['command'])}) had already ended ({_exit_text(item['p'].returncode)})." + self._left(pid_))

    def _left(self, but: str) -> str:
        """What else is still running, so a stop aimed at the wrong id shows."""
        on = [f"{i['id']} ({_short(i['command'])})" for i in self.items.values() if i["id"] != but and i["p"].poll() is None]
        return (" Still running: " + "; ".join(on) + ".") if on else " Nothing else of yours is running."

    def kill_all(self, by: str = ""):
        for item in list(self.items.values()):
            if item["p"].poll() is None:
                item["killed"] = True
                item["by"] = by
                _kill(item["p"], item["id"])

    def kill_foreground(self):
        """The agent is shutting down: background commands carry on (the next run adopts them, from the registry); the
        rest were part of a turn that is ending, and end with it."""
        for item in list(self.fg.values()):
            if item["p"].poll() is None:
                item["killed"] = True
                item["by"] = "the agent restarting"
                _kill(item["p"], item["id"])
        for item in list(self.items.values()):
            if item["p"].poll() is None:
                _registry_put(item)          # how far its output was read, kept


class BashOutput(Tool):
    name = "BashOutput"
    description = """What a background process printed since you last looked, and whether it still runs. filter: only
lines matching this regex."""
    schema = schema({"bash_id": {"type": "string"}, "filter": {"type": "string"}}, ["bash_id"])

    def summary(self, inp):
        return inp.get("bash_id", "")

    def run(self, ctx, inp):
        if not ctx.agent.procs.items:                # "is anything still running?": a plain answer, not a failure
            return Result("No background tasks are running in this chat. A command you start with run_in_background "
                          "gets an id; what you wait on otherwise (an agent, a message) arrives as a message by itself.")
        return ctx.agent.procs.output(inp["bash_id"], ctx, inp.get("filter") or "")


class KillShell(Tool):
    name = "KillShell"
    kind = "exec"
    description = "Stop a background process (and everything it started)."
    schema = schema({"shell_id": {"type": "string"}}, ["shell_id"])

    def summary(self, inp):
        return inp.get("shell_id", "")

    def run(self, ctx, inp):
        return ctx.agent.procs.kill(inp["shell_id"], by="the agent (KillShell)")
