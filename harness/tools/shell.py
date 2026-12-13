"""Shell commands. Every command writes to a log in the session's folder and is tailed from there, so its output streams
live to the watchers, and a command that outlives its timeout simply carries on as a background process instead of
being killed. Background processes are read with BashOutput, stopped with KillShell, and when one ends on its own the
agent is told (and woken if idle). The working folder a `cd` leaves carries over to the next command."""
from __future__ import annotations

import concurrent.futures
import os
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


def _argv(ctx: Context, command: str, cwd_file: str, cwd: str) -> list[str]:
    if ctx.sandbox:              # the file is written from inside: its folder is mounted there, where the command sees it
        inner = f"/run/agent/{os.path.basename(cwd_file)}"
        script = f"{command}\n__basalt_rc=$?\n{{ pwd > {inner}; }} 2>/dev/null\nexit $__basalt_rc\n"
        return ctx.sandbox.wrap(["bash", "-c", script], cwd, binds=[(os.path.dirname(cwd_file), "/run/agent")])
    script = f"{command}\n__basalt_rc=$?\n{{ pwd > {cwd_file}; }} 2>/dev/null\nexit $__basalt_rc\n"
    return ["bash", "-c", script]


# Every command starts from this one thread, which lives as long as the agent. bwrap's --die-with-parent asks the kernel to
# kill the sandbox when the THREAD that started it ends (PR_SET_PDEATHSIG follows the thread, not the process), and a
# turn's own thread ends with the turn: a background server died a second after the reply that started it.
_SPAWN = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="agent-spawn")


def _popen(*args, **kw) -> subprocess.Popen:
    return _SPAWN.submit(subprocess.Popen, *args, **kw).result()


def _kill(p: subprocess.Popen):
    try:
        os.killpg(p.pid, signal.SIGTERM)
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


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
or sleep; use Wait to wait for it). Prefer Read, Grep, Glob and Edit over cat, grep, find and sed. Nothing is
interactive: no stdin, so pass -y and similar flags and never open an editor or pager. Independent commands can be
several Bash calls in one reply; they run at the same time. Quote paths with spaces."""
    schema = schema({"command": {"type": "string"},
                     "description": {"type": "string", "description": "What it does, in 5-10 words"},
                     "timeout": {"type": "integer", "description": "Seconds before it moves to the background (default 120, at most 600)"},
                     "workdir": {"type": "string", "description": "Run it in this folder instead of the working folder"},
                     "run_in_background": {"type": "boolean"}}, ["command"])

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
            return Result(f"Started in the background as {item['id']} (pid {item['p'].pid}). Its output: BashOutput "
                          f"{item['id']}; you will be told when it ends.", display={"background": item["id"]})
        timeout = min(max(int(inp.get("timeout") or 120), 1), 600)
        start, pos = time.time(), 0
        while True:
            pos = self._pump(ctx, item, pos)
            if item["p"].poll() is not None:
                pos = self._pump(ctx, item, pos)
                break
            if ctx.cancelled.is_set():
                _kill(item["p"])
                self._pump(ctx, item, pos)
                procs.finish(item, quiet=True)
                return Result(self._text(item) + "\n[stopped by the user]", is_error=True,
                              display={"stopped": "user", "seconds": round(time.time() - start, 1)})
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
        procs.finish(item, quiet=True)
        text = self._text(item)
        if rc:
            text += f"\n[{_exit_text(rc)}]"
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
        self.lock = threading.Lock()

    def spawn(self, ctx: Context, command: str, description: str, cwd: str, keep_cwd: bool = True) -> dict:
        pid_ = "bg" + secrets.token_hex(3)
        out = ctx.session.dir / "output"
        out.mkdir(exist_ok=True)
        log = out / f"{pid_}.log"
        f = open(log, "wb")
        cwd_file = str(out / f".cwd-{pid_}")
        p = _popen(_argv(ctx, command, cwd_file, cwd), cwd=cwd if not ctx.sandbox else None, stdout=f,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
                             env={**os.environ, **ENV})
        f.close()
        return {"id": pid_, "p": p, "log": log, "read": 0, "seq": None, "started": time.time(), "command": command, "description": description,
                "cwd_file": cwd_file, "keep_cwd": keep_cwd, "session": ctx.session, "sandbox": ctx.sandbox,
                "killed": False, "notified": False}

    def background(self, ctx: Context, item: dict):
        ev = ctx.session.add("proc", id=item["id"], command=item["command"], description=item["description"],
                             state="running", started=time.time(), pid=item["p"].pid)
        item["seq"] = ev["seq"]
        with self.lock:
            self.items[item["id"]] = item
        threading.Thread(target=self._wait, args=(item,), daemon=True).start()

    def finish(self, item: dict, quiet: bool):
        """The command ended: carry its working folder over, and record the end of a background one."""
        try:
            new_cwd = open(item["cwd_file"]).read().strip()
            os.unlink(item["cwd_file"])
            if item["keep_cwd"] and new_cwd and not item["sandbox"] and os.path.isdir(new_cwd) and new_cwd != self.agent.cwd:
                self.agent.set_cwd(new_cwd)
        except OSError:
            pass
        rc = item["p"].returncode
        if item["seq"] is not None:
            item["session"].update(item["seq"], state="exited", exit=rc, ended=time.time())
        if not quiet and not item["killed"] and not item["notified"]:
            item["notified"] = True
            data = item["log"].read_bytes()
            new = data[item["read"]:].decode("utf-8", "replace").rstrip()
            item["read"] = len(data)
            tail = new[-TAIL:]
            self.agent.notify(f"Background process {item['id']} ({item['command'][:200]}) ended: {_exit_text(rc)}."
                              + (f" Its last output:\n{tail}" if tail else " It printed nothing new."),
                              kind="proc", ref=item["id"])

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

    def kill(self, pid_: str) -> Result:
        item = self.get(pid_)
        if item["p"].poll() is None:
            item["killed"] = True
            _kill(item["p"])
            return Result(f"Stopped {pid_}.")
        return Result(f"{pid_} had already ended ({_exit_text(item['p'].returncode)}).")

    def kill_all(self):
        for item in list(self.items.values()):
            if item["p"].poll() is None:
                item["killed"] = True
                _kill(item["p"])


class BashOutput(Tool):
    name = "BashOutput"
    description = """What a background process printed since you last looked, and whether it still runs. filter: only
lines matching this regex."""
    schema = schema({"bash_id": {"type": "string"}, "filter": {"type": "string"}}, ["bash_id"])

    def summary(self, inp):
        return inp.get("bash_id", "")

    def run(self, ctx, inp):
        return ctx.agent.procs.output(inp["bash_id"], ctx, inp.get("filter") or "")


class KillShell(Tool):
    name = "KillShell"
    kind = "exec"
    description = "Stop a background process (and everything it started)."
    schema = schema({"shell_id": {"type": "string"}}, ["shell_id"])

    def summary(self, inp):
        return inp.get("shell_id", "")

    def run(self, ctx, inp):
        return ctx.agent.procs.kill(inp["shell_id"])
