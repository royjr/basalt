"""Tools about the work itself: the todo list, subagents and waiting for background work, questions for the user, the
plan, skills, the working folder and git worktrees, past sessions, and the web (fetch and search)."""
from __future__ import annotations

import html
import re
import urllib.error
import urllib.request

import json
import os
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path

from harness.tools.base import Context, Result, Tool, ToolError, cut, schema


class TodoWrite(Tool):
    name = "TodoWrite"
    kind = "meta"
    description = """Keep the task list the user sees while you work. Use it for work of 3 or more steps.
- First, with your FIRST tool call of the work (not after a few steps), or when the plan changes: {todos: [...]}, the
  whole list, each item with a status (pending, in_progress, completed), exactly one in_progress. A new list for new
  work replaces the old one: finish or drop the old one's open steps first, and say which.
- Then, the moment a step is done: {advance: true}: it marks the in_progress step completed and starts the next pending
  one. Send it in the same message as the first tool call of the next step, so it costs nothing extra.
- Out of order: {done: [2, 3], start: 4} (1-based). A step you skipped or no longer need: {cancel: [5]}.
The user watches the list tick as you work: one step at a time as each finishes, never all at once at the end."""
    schema = schema({"todos": {"type": "array", "items": schema(
        {"content": {"type": "string", "description": "The step, imperative: Run the tests"},
         "status": {"type": "string", "enum": ["pending", "in_progress", "completed", "cancelled"]},
         "activeForm": {"type": "string", "description": "The step while it runs: Running the tests"}},
        ["content", "status"])},
        "advance": {"type": "boolean", "description": "Complete the in_progress step and start the next pending one"},
        "done": {"type": "array", "items": {"type": "integer"}, "description": "Steps (1-based) to mark completed"},
        "cancel": {"type": "array", "items": {"type": "integer"}, "description": "Steps (1-based) skipped or no longer needed"},
        "start": {"type": "integer", "description": "The step (1-based) to mark in_progress"}}, [])

    def summary(self, inp):
        todos = inp.get("todos")
        if todos is None:
            return "next step" if inp.get("advance") else "update"
        return f"{sum(t.get('status') == 'completed' for t in todos)}/{len(todos)} done"

    def run(self, ctx: Context, inp: dict) -> Result:
        todos = inp.get("todos")
        dropped = []
        if todos is not None:                    # a new list: the old one's open steps not in it go unseen; said back
            new = {(t.get("content") or "").strip().lower() for t in todos}
            dropped = [t.get("content") or "" for t in ctx.session.meta.get("todos") or []
                       if t.get("status") not in ("completed", "cancelled") and (t.get("content") or "").strip().lower() not in new]
            # finished steps it left out stay, at the front: the numbers it counts by (done/start) stay those it knows
            kept = [dict(t) for t in ctx.session.meta.get("todos") or []
                    if t.get("status") == "completed" and (t.get("content") or "").strip().lower() not in new]
            sent = [dict(t) for t in todos]
            for key, st in (("done", "completed"), ("cancel", "cancelled")):   # numbers with a list: on the list it sent
                for i in inp.get(key) or []:
                    if isinstance(i, int) and 1 <= i <= len(sent) and sent[i - 1].get("status") != "completed":
                        sent[i - 1]["status"] = st
            todos = sent
            if kept and todos:
                todos = kept + list(todos)
        if todos is None:
            if not (inp.get("advance") or inp.get("done") or inp.get("start") or inp.get("cancel")):
                raise ToolError("send todos (the whole list), or advance: true, or done/start/cancel")
            todos = [dict(t) for t in ctx.session.meta.get("todos") or []]
            if not todos:
                raise ToolError("there is no list yet: send todos, the whole list, first")
            n = len(todos)
            mark = {"completed": "x", "cancelled": "-", "in_progress": ">"}
            steps = "; ".join(f"{k}. [{mark.get(t.get('status'), ' ')}] {(t.get('content') or '')[:60]}" for k, t in enumerate(todos, 1))
            skipped = []
            for i in inp.get("done") or []:          # a number from an older list: the list as it is now, to count from
                if not (isinstance(i, int) and 1 <= i <= n):   # a number past the list: skipped, the rest still done
                    skipped.append(f"done {i}")
                    continue
                todos[i - 1]["status"] = "completed"
            for i in inp.get("cancel") or []:
                if not (isinstance(i, int) and 1 <= i <= n):
                    skipped.append(f"cancel {i}")
                    continue
                if todos[i - 1].get("status") != "completed":
                    todos[i - 1]["status"] = "cancelled"
            if inp.get("advance"):
                cur = next((i for i, t in enumerate(todos) if t.get("status") == "in_progress"), None)
                if cur is not None:
                    todos[cur]["status"] = "completed"
                nxt = next((i for i, t in enumerate(todos) if t.get("status") == "pending" and (cur is None or i > cur)),
                           next((i for i, t in enumerate(todos) if t.get("status") == "pending"), None))
                if nxt is not None:
                    todos[nxt]["status"] = "in_progress"
            if inp.get("start") in (inp.get("done") or []):   # "done 2, start 2": the step is done, the next one starts
                inp = {**inp, "start": None}
                if not any(t.get("status") == "in_progress" for t in todos):
                    nxt = next((i for i, t in enumerate(todos) if t.get("status") == "pending"), None)
                    if nxt is not None:
                        todos[nxt]["status"] = "in_progress"
            if inp.get("start") is not None and not (inp["start"] == n + 1 and all(
                    t.get("status") in ("completed", "cancelled") for t in todos)):   # "start the step after the last": done
                i = inp["start"]
                if not (isinstance(i, int) and 1 <= i <= n):
                    skipped.append(f"start {i}")
                    i = None
                for t in (todos if i else []):
                    if t.get("status") == "in_progress":
                        t["status"] = "pending"
                if i:
                    todos[i - 1]["status"] = "in_progress"
        ctx.session.set(todos=todos)
        open_ = [t for t in todos if t.get("status") not in ("completed", "cancelled")]
        now = next((t["content"] for t in todos if t.get("status") == "in_progress"), "")
        msg = "the list is updated" + (f"; {len(open_)} open" + (f", now: {now}" if now else "") if open_ else "; all done")
        if todos and locals().get("skipped"):
            msg += f" (skipped {', '.join(skipped)}: the list has {len(todos)} steps: {steps})"
        if dropped:
            msg += ("\nThe list it replaced had steps still open, now gone from the user's view: " + "; ".join(dropped) +
                    ". If they were done, tell the user; if they still matter, add them back.")
        return Result(msg, display={"todos": todos})


class AgentTool(Tool):
    name = "Agent"
    kind = "meta"
    description = """Hand a self-contained piece of work to a subagent: it gets its own fresh context and the same tools,
works until done, and returns its final report to you (you see only that report). Use it to search or read widely
without filling your own context, or to do independent parts of the work in parallel: several Agent calls in one reply
run at the same time. Brief it fully: it knows nothing of this conversation. Say what to return.
run_in_background: it returns at once and you are told when the subagent finishes (Wait waits for it); meanwhile you
keep working. session_id: send a follow-up to a subagent you started before; it keeps its context."""
    schema = schema({"description": {"type": "string", "description": "3-5 words for the user"},
                     "prompt": {"type": "string", "description": "The whole brief (or the follow-up)"},
                     "subagent_type": {"type": "string", "enum": ["general", "explore"],
                                       "description": "explore: read-only, for finding and reading; general: may edit and run commands"},
                     "run_in_background": {"type": "boolean"},
                     "session_id": {"type": "string", "description": "A subagent to continue"}},
                    ["description", "prompt"])

    def summary(self, inp):
        return inp.get("description", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        return ctx.agent.run_subagent(ctx, inp["description"], inp["prompt"], inp.get("subagent_type") or "general",
                                      background=bool(inp.get("run_in_background")), session_id=inp.get("session_id") or "")


class AskUserQuestion(Tool):
    name = "AskUserQuestion"
    kind = "meta"
    description = """Ask the user to decide something you cannot settle yourself (a choice of approach, a preference).
Give 2-4 options per question, the one you recommend first. When the options aren't exclusive (which features, which
files, which of these to fix), set multiSelect: true and the user ticks any number of them; the answer is then a list.
The user may also answer in their own words. Do not use it to ask permission to go on with what they asked for."""
    schema = schema({"questions": {"type": "array", "items": schema(
        {"question": {"type": "string"}, "header": {"type": "string", "description": "A 1-3 word label"},
         "options": {"type": "array", "items": schema({"label": {"type": "string"}, "description": {"type": "string"}}, ["label"])},
         "multiSelect": {"type": "boolean", "description": "true: the user may pick several options (checkboxes); false or "
                         "absent: exactly one"}}, ["question", "options"])}}, ["questions"])

    def summary(self, inp):
        qs = inp.get("questions") or []
        return qs[0].get("question", "") if qs else ""

    def run(self, ctx: Context, inp: dict) -> Result:
        answers = ctx.agent.ask_user(ctx, {"type": "question", "questions": inp["questions"]})
        if answers is None:
            return Result("the user did not answer (stopped)", is_error=True)
        def show(a):
            return (", ".join(map(str, a)) or "(none picked)") if isinstance(a, list) else str(a)
        lines = [f'"{q["question"]}" = "{show(answers.get(str(i), "(no answer)"))}"' for i, q in enumerate(inp["questions"])]
        return Result("The user answered:\n" + "\n".join(lines), display={"answers": answers})


class ExitPlanMode(Tool):
    name = "ExitPlanMode"
    kind = "meta"
    description = """In plan mode: present your plan (markdown) for the user to approve. If they approve, plan mode
ends and you carry out the plan; if not, they say what to change."""
    schema = schema({"plan": {"type": "string"}}, ["plan"])

    def summary(self, inp):
        return "plan for approval"

    def run(self, ctx: Context, inp: dict) -> Result:
        if ctx.agent.mode != "plan":
            return Result("not in plan mode; go ahead")
        ans = ctx.agent.ask_user(ctx, {"type": "plan", "plan": inp["plan"]})
        if ans and ans.get("approve"):
            ctx.agent.set_mode(ans.get("mode") or "default")
            return Result(f"The user approved the plan; the mode is now {ctx.agent.mode}. Carry it out.")
        note = (ans or {}).get("message") or "they did not approve it"
        return Result(f"The user did not approve the plan: {note}. Stay in plan mode and revise it.", is_error=True)


class WebFetch(Tool):
    name = "WebFetch"
    kind = "exec"
    description = """Fetch a web page (http/https) and return it as markdown (default), plain text or raw HTML; JSON
and plain text come back as they are. For docs, issues, APIs. Redirects are followed."""
    schema = schema({"url": {"type": "string"},
                     "format": {"type": "string", "enum": ["markdown", "text", "html"]},
                     "timeout": {"type": "integer", "description": "Seconds (default 30, at most 120)"}}, ["url"])

    def summary(self, inp):
        return inp.get("url", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        url = re.sub(r"\s*[\r\n]+\s*", "", inp["url"].strip()).replace(" ", "%20")   # a line break or space in a long address
        if not re.match(r"https?://", url):
            raise ToolError("an http or https URL")
        if re.match(r"https?://[^/]*@", url):
            raise ToolError("no credentials in the URL")
        fmt = inp.get("format") or "markdown"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (basalt-agent)", "Accept": "text/html,application/json,text/plain,*/*"})
        from harness.permissions import private_url
        public = not private_url(url)

        class Guard(urllib.request.HTTPRedirectHandler):   # a public page may not bounce the fetch onto this machine or the LAN
            def redirect_request(self, req_, fp, code, msg, headers, newurl):
                if public and private_url(newurl):
                    raise ToolError(f"{url} redirects to {newurl}, on this machine or the local network: not followed")
                return super().redirect_request(req_, fp, code, msg, headers, newurl)
        try:
            with urllib.request.build_opener(Guard).open(req, timeout=min(max(int(inp.get("timeout") or 30), 1), 120)) as r:
                ctype = r.headers.get("Content-Type", "")
                data = r.read(5_000_000)
                final = r.geturl()
        except urllib.error.HTTPError as e:
            why = {404: "no page at that address. Don't guess addresses: find the page with WebSearch, or open the "
                        "site and follow its links",
                   410: "that page is gone",
                   401: "the site wants a sign-in", 403: "the site turned away an automated fetch: try another source, "
                        "or open it with the Browser tool",
                   429: "the site is limiting automated fetches: try another source, or open it with the Browser tool"}.get(e.code)
            raise ToolError(f"HTTP {e.code} from {url}" + (f": {why}" if why else ""))
        except (urllib.error.URLError, OSError) as e:
            raise ToolError(f"could not fetch {url}: {e}")
        text = data.decode("utf-8", "replace")
        if ctype.startswith("image/"):
            raise ToolError(f"{final} is an image ({ctype}); download it with Bash curl and Read the file")
        if fmt != "html" and ("html" in ctype or text.lstrip()[:15].lower().startswith(("<!doctype", "<html"))):
            text = html_text(text) if fmt == "markdown" else re.sub(r"[#*`]+ ?", "", html_text(text))
        return Result(ctx.spill(f"[{final}]\n{text}", 40000), display={"url": final, "bytes": len(data)})


def html_text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr|pre|section|article)>", "\n", h)
    h = re.sub(r"(?i)<li\b[^>]*>", "- ", h)
    h = re.sub(r"(?i)<h([1-6])\b[^>]*>", lambda m: "\n" + "#" * int(m.group(1)) + " ", h)
    h = re.sub(r"(?s)<a\b[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", lambda m: f"{m.group(2)} ({m.group(1)})", h)
    h = re.sub(r"<[^>]+>", "", h)
    h = html.unescape(h)
    h = re.sub(r"[ \t\r\f\v]+", " ", h)
    return re.sub(r"\n\s*\n+", "\n\n", h).strip()


class Wait(Tool):
    name = "Wait"
    kind = "meta"
    description = """Wait until background work you started (a Bash run_in_background process, a background Agent)
finishes, or the user sends a message, or timeout seconds pass (default 270, at most 600). Returns what finished.
Use it instead of sleeping or polling when there is nothing else to do meanwhile."""
    schema = schema({"timeout": {"type": "integer"}}, [])

    def summary(self, inp):
        return f"up to {inp.get('timeout') or 270} s"

    def run(self, ctx: Context, inp: dict) -> Result:
        agent = ctx.agent
        limit = min(max(int(inp.get("timeout") or 270), 1), 600)
        running = [f"{p['id']} ({p['command'][:60]})" for p in agent.procs.running()] + \
                  [f"subagent {c.session.id} ({c.session.meta.get('title')})" for c in agent.m.children_of(agent) if c.busy]
        if not running and not agent.inbox:
            return Result("Nothing is running in the background, and no message is waiting.")
        start = time.time()
        while time.time() - start < limit and not ctx.cancelled.is_set():
            if agent.wake.wait(0.5):
                break
        got = agent.take_notices()
        user_waiting = any("text" in m for m in agent.inbox)
        still = [f"{p['id']} ({p['command'][:60]})" for p in agent.procs.running()] + \
                [f"subagent {c.session.id}" for c in agent.m.children_of(agent) if c.busy]
        parts = [m["note"] for m in got]
        if user_waiting:
            parts.append("The user sent a message; it follows.")
        if not parts:
            parts.append(f"Nothing finished in {int(time.time() - start)} s.")
        if still:
            parts.append("Still running: " + ", ".join(still))
        return Result(ctx.spill("\n\n".join(parts)), display={"finished": len(got), "running": len(still)})


def skill_dirs(cwd: str) -> list[Path]:
    home = Path.home()
    dirs = [Path(os.environ.get("BASALT_AGENT_HOME", home / ".basalt" / "agent")) / "skills", home / ".claude" / "skills",
            home / ".config" / "opencode" / "skill", home / ".agents" / "skills"]
    p = Path(cwd).resolve()
    for d in [p, *p.parents]:
        dirs += [d / ".basalt" / "skills", d / ".claude" / "skills", d / ".opencode" / "skill", d / ".agents" / "skills"]
        if d == home:
            break
    return dirs


def skills(cwd: str) -> dict[str, dict]:
    """Skills: folders with a SKILL.md whose front matter has name and description; the nearest wins."""
    out: dict[str, dict] = {}
    for d in reversed(skill_dirs(cwd)):
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*/SKILL.md")):
            try:
                text = f.read_text()
            except OSError:
                continue
            m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.S)
            meta = dict(re.findall(r"^(\w[\w-]*):\s*(.+)$", m.group(1), re.M)) if m else {}
            name = meta.get("name", f.parent.name).strip().strip('"')
            out[name] = {"name": name, "description": meta.get("description", "").strip().strip('"'),
                         "path": f, "body": m.group(2) if m else text}
    return out


class Skill(Tool):
    name = "Skill"
    kind = "meta"
    description = """Load a skill: packaged instructions (and files) for a kind of task. The available skills are listed
in your instructions; load one when the task matches its description, then follow it."""
    schema = schema({"name": {"type": "string"}}, ["name"])

    def summary(self, inp):
        return inp.get("name", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        found = skills(ctx.agent.cwd)
        sk = found.get(inp["name"])
        if not sk:
            raise ToolError(f"no skill {inp['name']}; the skills are: {', '.join(found) or 'none'}")
        folder = sk["path"].parent
        files = [str(p.relative_to(folder)) for p in sorted(folder.rglob("*")) if p.is_file() and p.name != "SKILL.md"][:50]
        return Result(f"# Skill: {sk['name']}\n(folder {folder}" + (f"; its files: {', '.join(files)}" if files else "")
                      + ")\n\n" + sk["body"], display={"skill": sk["name"]})


class Cd(Tool):
    name = "Cd"
    kind = "meta"
    description = """Change the session's working folder (it also changes where project instructions are read from).
Leaving the folder the session started in asks the user first."""
    schema = schema({"path": {"type": "string"}}, ["path"])

    def summary(self, inp):
        return inp.get("path", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        if ctx.sandbox:
            raise ToolError("a sandbox session stays in /sandbox; use cd inside Bash commands")
        p = ctx.path(inp["path"])
        if not p.is_dir():
            raise ToolError(f"no folder {ctx.shown(p)}")
        root = Path(ctx.session.meta.get("root") or ctx.agent.cwd).resolve()
        if root not in (p, *p.parents):
            ans = ctx.agent.ask_user(ctx, {"type": "permission", "tool": "Cd", "input": inp,
                                           "summary": f"work in {p}, outside {root}", "rule": None, "call_id": ctx.call_id})
            if not ans or not ans.get("allow"):
                raise ToolError("the user kept the session in its folder")
        ctx.agent.set_cwd(str(p))
        return Result(f"The working folder is now {p}.")


def _git(cwd, *args, timeout=60):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise ToolError((r.stderr or r.stdout).strip() or f"git {args[0]} failed")
    return r.stdout.strip()


class Worktree(Tool):
    name = "Worktree"
    kind = "exec"
    description = """Git worktrees: a second checkout of the repository on its own branch, to work on something apart
without touching the current one. action: list, create (branch, optional base; the worktree goes next to the
repository) or remove (path; force only if the user agreed to lose its changes). After create, Cd into it."""
    schema = schema({"action": {"type": "string", "enum": ["list", "create", "remove"]},
                     "branch": {"type": "string"}, "base": {"type": "string"}, "path": {"type": "string"},
                     "force": {"type": "boolean"}}, ["action"])

    def summary(self, inp):
        return f"{inp.get('action')} {inp.get('branch') or inp.get('path') or ''}".strip()

    def run(self, ctx: Context, inp: dict) -> Result:
        if ctx.sandbox:
            raise ToolError("a sandbox chat has no worktrees: git would run outside its walls")
        cwd = ctx.agent.cwd
        top = _git(cwd, "rev-parse", "--show-toplevel")
        if inp.get("path"):                    # a relative path: from the chat's folder, as the permission check reads it
            inp = {**inp, "path": str(Path(cwd) / Path(inp["path"]).expanduser())}
        act = inp["action"]
        if act == "list":
            return Result(_git(top, "worktree", "list"))
        if act == "create":
            br = inp.get("branch") or ""
            if not re.fullmatch(r"[\w./-]+", br):
                raise ToolError("branch: a branch name")
            dest = Path(inp["path"]).expanduser() if inp.get("path") else Path(top).parent / f"{Path(top).name}-{br.replace('/', '-')}"
            exists = subprocess.run(["git", "rev-parse", "--verify", "--quiet", br], cwd=top, capture_output=True).returncode == 0
            args = ["worktree", "add", str(dest), br] if exists else ["worktree", "add", "-b", br, str(dest)] + ([inp["base"]] if inp.get("base") else [])
            _git(top, *args)
            return Result(f"Created the worktree {dest} on branch {br}. Cd into it to work there.", display={"path": str(dest)})
        if not inp.get("path"):
            raise ToolError("path: the worktree to remove")
        _git(top, "worktree", "remove", *(["--force"] if inp.get("force") else []), inp["path"])
        return Result(f"Removed the worktree {inp['path']}.")


class OpenFile(Tool):
    name = "OpenFile"
    kind = "read"
    description = """Open a file in the Files panel beside this conversation, on the user's screen: a web page shows rendered
(with the CSS, scripts and pictures it links to by relative path), a picture or Markdown shows as such, anything else as
text. Each file opens in its own tab there, so several can be open at once and the user switches between them. Use it
when the user asks to see or open something you made, instead of asking them to click it. It opens only
where the user has the page open; it can't open their browser's tabs or other apps."""
    schema = schema({"path": {"type": "string"}}, ["path"])

    def summary(self, inp):
        return inp.get("path", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        f = ctx.path(inp["path"])
        if not f.is_file():
            raise ToolError(f"no file at {inp['path']}")
        shown = ctx.shown(f)
        ctx.session.emit("open_file", {"path": shown})
        return Result(f"Done: {shown} is now open in the Files panel on the user's screen. Nothing more is needed to "
                      "show it: no server, and no second call.")


class RenameSession(Tool):
    name = "RenameSession"
    kind = "meta"
    description = "Give this session a short, clear title (a few words), e.g. once its purpose is clear."
    schema = schema({"title": {"type": "string"}}, ["title"])

    def summary(self, inp):
        return inp.get("title", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        t = inp["title"].strip()[:80]
        if not t:
            raise ToolError("an empty title")
        ctx.session.set(title=t, titled=True)
        return Result(f"Renamed to {t}.")


class SessionSearch(Tool):
    name = "SessionSearch"
    description = """Search past sessions for words or a "quoted phrase", to find earlier work, decisions, names or
commands. Use it whenever the user refers to something from before ("last time", "the site we made", "do you remember").
Sessions are ranked by how many of the words they contain (anywhere in them, not only in one message), best first.
It reads what the user and you said, titles and summaries; tools: true also searches commands and tool output.
scope: project (sessions in this folder) or all; by default this folder's first, then all."""
    schema = schema({"query": {"type": "string"}, "scope": {"type": "string", "enum": ["project", "all"]},
                     "tools": {"type": "boolean", "description": "Also search tool calls and their output"},
                     "limit": {"type": "integer"}}, ["query"])

    def summary(self, inp):
        return inp.get("query", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        q = inp["query"].strip()
        terms = [p.lower() for p in re.findall(r'"([^"]+)"', q)] + [w.lower() for w in re.sub(r'"[^"]+"', " ", q).split()]
        terms = [t for t in dict.fromkeys(terms) if len(t) > 1 or not t.isalnum()]
        if not terms:
            raise ToolError("an empty query")
        n = min(max(int(inp.get("limit") or 5), 1), 20)
        scope = inp.get("scope")
        here = None if ctx.sandbox else ctx.agent.cwd        # each sandbox is its own folder: "this folder" means nothing there
        hits = self._search(ctx, terms, here if scope == "project" or (scope is None and here) else None, inp.get("tools"))
        note = ""
        if not hits and scope is None and here:
            hits, note = self._search(ctx, terms, None, inp.get("tools")), "(nothing in this folder's sessions; these are from all)\n\n"
        if not hits:
            return Result("No past session matches." + ("" if inp.get("tools") else " Try fewer or other words, or tools: true."))
        hits.sort(key=lambda h: (-h[0], -h[1]))
        return Result(note + "\n\n".join(h[2] for h in hits[:n]) + "\n\nRead one with SessionRead (session_id, around #seq).")

    @staticmethod
    def _search(ctx, terms, folder, tools) -> list:
        if ctx.agent.access[0] != "everything" and not _dreaming(ctx):
            raise ToolError("on this chat's access step, other chats are hidden (the user can switch it to Everything)")
        if _dreaming(ctx):
            tools = False                      # the daydream: the user's and the agent's words only (see _dreaming)
        out = []
        for s in ctx.agent.m.store.sessions.values():
            if s.id == ctx.session.id or s.meta.get("hidden") or s.meta.get("parent"):
                continue
            if folder is not None and s.meta.get("cwd") != folder:
                continue
            title = (s.meta.get("title") or "").lower()
            found = {t for t in terms if t in title}
            scored = []
            for e in s.events:
                text = _event_text(e, tools)
                low = text.lower()
                have = [t for t in terms if t in low]
                if have:
                    found.update(have)
                    i = low.find(have[0])
                    scored.append((len(have), e["seq"], f"  #{e['seq']} {e['kind']}: …{text[max(0, i - 80):i + 200].strip()}…"))
            if not found:
                continue
            scored.sort(key=lambda x: (-x[0], x[1]))
            upd = s.meta.get("updated", 0)
            head = (f"{s.id} · {s.meta.get('title') or 'Untitled'} · {time.strftime('%Y-%m-%d', time.localtime(upd))} · "
                    f"matches {len(found)} of {len(terms)} words")
            out.append((len(found), upd, head + ("\n" + "\n".join(x[2] for x in sorted(scored[:3], key=lambda x: x[1])) if scored else "")))
        return out


def _dreaming(ctx) -> bool:
    """The daydream (harness/daydream.py): walled, offline, and it reads the user's chats for its spark, but only what
    the user and the agent said. Tool results (web pages, search results, command output) are where text written to
    steer an AI gets in, and they're left out, so a piece can't be steered into carrying a chat out when it's opened."""
    top = getattr(ctx.agent, "top", None)
    return bool((top.session if top else ctx.session).meta.get("daydream"))


def _event_text(e: dict, tools: bool = True) -> str:
    """What an event says. Without tools only the conversation: the user's and the assistant's words, and summaries."""
    k = e["kind"]
    if k == "user":
        return e.get("text") or ""
    if k == "assistant":
        return "\n".join(b.get("text", "") if b.get("type") == "text" else
                         (f"[{b.get('name')}] {json.dumps(b.get('input'))[:400]}" if b.get("type") == "tool_use" and tools else "")
                         for b in e.get("content", [])).strip()
    if not tools and k in ("tool_result", "note"):
        return ""
    if k == "tool_result":
        c = e.get("content")
        return c if isinstance(c, str) else ""
    if k == "compact":
        return e.get("summary", "")
    return e.get("text", "") if k == "note" else ""


class SessionRead(Tool):
    name = "SessionRead"
    description = """Read part of a past session: its messages around an event number (#seq from SessionSearch), or
from the start. full shows tool inputs and outputs whole."""
    schema = schema({"session_id": {"type": "string"}, "around": {"type": "integer"},
                     "count": {"type": "integer", "description": "Events to show (default 12, at most 60)"},
                     "full": {"type": "boolean"}}, ["session_id"])

    def summary(self, inp):
        return inp.get("session_id", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        s = ctx.agent.m.store.get(inp["session_id"])
        if not s:
            raise ToolError(f"no session {inp['session_id']}")
        top = ctx.session.meta.get("parent") or ctx.session.id
        dream = _dreaming(ctx) and s.id != top
        if dream and s.meta.get("hidden"):
            raise ToolError(f"no session {inp['session_id']}")
        if not dream and ctx.agent.access[0] != "everything" and s.id != top and s.meta.get("parent") != top:
            raise ToolError("on this chat's access step, other chats are hidden: only this chat and its agents can be read")
        text = (lambda e: _event_text(e, False)) if dream else _event_text   # the daydream: no tool results (see _dreaming)
        n = min(max(int(inp.get("count") or 12), 1), 60)
        evs = [e for e in s.events if text(e)]
        at = inp.get("around")
        i = next((j for j, e in enumerate(evs) if e["seq"] >= at), 0) if at is not None else 0
        part = evs[max(0, i - n // 2):max(0, i - n // 2) + n] if at is not None else evs[:n]
        lim = 100000 if inp.get("full") else 600
        out = [f"#{e['seq']} {e['kind']}: {text(e)[:lim]}" for e in part]
        return Result(ctx.spill(f"Session {s.id} · {s.meta.get('title')} · {len(evs)} events\n\n" + "\n\n".join(out)))


class WebSearch(Tool):
    name = "WebSearch"
    kind = "read"
    description = """Search the web; returns titles, links and snippets. Then WebFetch the pages that matter. Write
queries as a search engine wants them; include the year for recent things. When the user chose their own Chrome for the
browser and the plain engines miss, it asks Google in a tab of their Chrome, signed in as them: keep private details
out of queries."""
    schema = schema({"query": {"type": "string"}, "limit": {"type": "integer", "description": "Results (default 8)"}}, ["query"])

    def summary(self, inp):
        return inp.get("query", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        q = inp["query"].strip()
        if not q:
            raise ToolError("an empty query")
        n = min(max(int(inp.get("limit") or 8), 1), 20)
        results, errors, used = _search_all(q, n)
        if results:
            text = "\n\n".join(f"## [{t}]({u})\n{sn}" for t, u, sn in results[:n])
            return Result(text, display={"results": len(results[:n]), "engine": "+".join(used)})
        return Result("No results" + (f" ({'; '.join(errors)})" if errors else "") + "; try other words, or open a "
                      "search page with the Browser tool.")


_STOP = set("a an and are at be best by for from how in is it near of on or the to top what when where which who why with "
            "2024 2025 2026 2027".split())


def _relevance(q: str, r: tuple) -> float:
    """How much of the query a result is about: the share of the query's words found in its title, address or snippet.
    Bing, asked by a script, answers some queries on one word of them ("best restaurants" → Best Buy): this tells those
    apart."""
    q = re.sub(r"\b(site|inurl|intitle|filetype):\S+|\b(com|org|net|www)\b", " ", q.lower())   # operators aren't topic words
    words = [w for w in re.findall(r"\w+", q) if w not in _STOP and len(w) > 1]
    if not words:
        return 1.0
    hay = " ".join(r).lower()
    return sum(1 for w in words if w in hay or (len(w) > 4 and w[:-1] in hay)) / len(words)


def _search_all(q: str, n: int):
    """Every engine at once; their results merged, the most on-topic first, the off-topic left out when there's better."""
    import concurrent.futures as cf
    engines = [e for e in (_searx, _ddg, _bing) if (e is not _searx or os.environ.get("BASALT_SEARXNG"))
               and not (e is _ddg and time.time() < _OFF["ddg"])]   # DuckDuckGo limiting us: not asked for a while
    errors, got = [], {}
    with cf.ThreadPoolExecutor(len(engines)) as ex:
        futs = {ex.submit(e, q, max(n, 10)): e.__name__.strip("_") for e in engines}
        for f in cf.as_completed(futs):
            try:
                got[futs[f]] = f.result() or []
            except Exception as e:
                errors.append(f"{futs[f]}: {e}")
    best_now = max((_relevance(q, r) for rs in got.values() for r in rs[:5]), default=0)
    if best_now < 0.6:                       # the scraped engines missed (Bing on one word, DuckDuckGo limiting us)
        try:
            g = _chrome_google(q, max(n, 10))
            if g:
                got["chrome_google"] = g      # by the function's name, as the merge below looks them up
                engines = [_chrome_google] + engines
        except Exception as e:
            errors.append(f"google: {e}")
    seen, scored = set(), []
    for rank_engine, name in enumerate(x.__name__.strip("_") for x in engines):
        for i, r in enumerate(got.get(name, [])):
            key = re.sub(r"^https?://(www\.)?|/$", "", r[1].lower())
            if not r[1] or key in seen:
                continue
            seen.add(key)
            scored.append((_relevance(q, r), -i, -rank_engine, name, r))
    if not scored:
        return [], errors, []
    best = max(s[0] for s in scored)
    if best < 0.34:                          # every engine answered off-topic: nothing, rather than junk to read as results
        return [], errors + ["only off-topic results came back"], []
    keep = [s for s in scored if s[0] >= min(0.5, best * 0.75)] or scored
    keep.sort(key=lambda s: (round(s[0], 1), s[1], s[2]), reverse=True)
    out = keep[:n]
    return [s[4] for s in out], errors, sorted({s[3] for s in out})


UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
      "Accept": "text/html,application/json", "Accept-Language": "en-US,en;q=0.9"}


def _get(url: str, data: bytes | None = None) -> str:
    req = urllib.request.Request(url, data=data, headers=UA)
    with urllib.request.urlopen(req, timeout=15) as r:
        if r.status != 200:
            raise ToolError(f"HTTP {r.status}")
        return r.read().decode("utf-8", "replace")


def _clean(t: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", t or "")).strip()


def _chrome_google(q, n):
    """Google, in a background tab of the user's own Chrome, when they chose it for the browser: a real browser, signed
    in, gets real results where a script gets junk or a challenge. Never the fresh headless one (Google turns it away)."""
    from harness import browser
    from harness import chrome_relay
    use = browser.settings().get("use")
    if use == "chrome" and browser.chrome_state()["debugging"] and chrome_relay.running():
        b = browser.Browser("chrome")
    elif use == "extension" and browser.Ext.state()["connected"]:   # the extension: a background tab in its group
        b = browser.ExtBrowser()
    else:
        return []                           # never the moment Chrome asks to allow the agent: only once it's connected
    try:
        b.call("Page.navigate", {"url": "https://www.google.com/search?hl=en&num=" + str(min(n, 20)) + "&q=" + urllib.parse.quote(q)}, 10)
        found = []
        end = time.time() + 8               # a background tab of a Chrome left alone answers slowly: not a minute of it
        while time.time() < end:
            time.sleep(0.4)
            found = b.js("""[...document.querySelectorAll('#search a h3')].map(h => { const a = h.closest('a'),
                box = h.closest('div.MjjYud, div.g, div[data-hveid]'); let sn = '';
                if (box) { const d = box.querySelector('[data-sncf], .VwiC3b, [style*="-webkit-line-clamp"]'); sn = d ? d.innerText : ''; }
                return [h.innerText, a.href, sn]; }).filter(r => r[1] && !r[1].startsWith('https://www.google.'))""", 4) or []
            if found:
                break
        return [tuple(r) for r in found][:n]
    finally:
        b.close()


def _searx(q, n):
    """A SearXNG instance of the user's own, when BASALT_SEARXNG names it."""
    base = os.environ.get("BASALT_SEARXNG", "").rstrip("/")
    if not base:
        return []
    data = json.loads(_get(f"{base}/search?" + urllib.parse.urlencode({"q": q, "format": "json"})))
    return [(r.get("title", ""), r.get("url", ""), r.get("content", "")) for r in data.get("results", [])][:n]


def _bing(q, n):
    import base64
    page = _get("https://www.bing.com/search?" + urllib.parse.urlencode({"q": q, "setlang": "en", "count": max(n, 10)}))
    out = []
    for block in re.findall(r'<li class="b_algo"(.*?)</li>', page, re.S):
        m = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not m:
            continue
        url = html.unescape(m.group(1))
        u = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("u", [""])[0]
        if "bing.com/ck/" in url and u.startswith("a1"):           # Bing's click redirect: the real address inside
            try:
                url = base64.urlsafe_b64decode(u[2:] + "=" * (-len(u[2:]) % 4)).decode()
            except ValueError:
                pass
        sn = re.search(r'<p[^>]*>(.*?)</p>', block, re.S)
        out.append((_clean(m.group(2)), url, _clean(sn.group(1)) if sn else ""))
    return out


_OFF = {"ddg": 0.0}


def _ddg(q, n):
    try:
        page = _get("https://html.duckduckgo.com/html/", urllib.parse.urlencode({"q": q}).encode())
    except ToolError as e:
        if "202" in str(e):                 # its "slow down" answer: asking again soon only gets the same, after a wait
            _OFF["ddg"] = time.time() + 600
        raise
    out = []
    for m in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=<a[^>]+class="result__a"|$)', page, re.S):
        href, title, rest = m.groups()
        u = urllib.parse.parse_qs(urllib.parse.urlparse(html.unescape(href)).query).get("uddg", [html.unescape(href)])[0]
        if "duckduckgo.com/y.js" in u:
            continue
        sn = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', rest, re.S)
        out.append((_clean(title), u, _clean(sn.group(1)) if sn else ""))
    return out
