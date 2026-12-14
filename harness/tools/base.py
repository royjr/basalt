"""What every tool shares: its declaration for the model, its kind for the permission check, and the context it runs in."""
from __future__ import annotations

import difflib
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

MAX_OUT = 30000          # characters of output a tool hands the model


@dataclass
class Result:
    content: Any                       # text, or a list of content blocks (an image)
    is_error: bool = False
    display: dict = field(default_factory=dict)   # what the UI shows beside the result: a diff, an exit code


class ToolError(Exception):
    pass


@dataclass
class Context:
    session: Any                       # store.Session
    cwd: str                           # where the session works (the sandbox's folder for a sandbox)
    call_id: str = ""
    cancelled: threading.Event = field(default_factory=threading.Event)
    agent: Any = None                  # the Agent, for subagents and the background processes
    sandbox: Any = None                # sandbox.Sandbox, or None
    unwalled: bool = False             # the user allowed this one command past the chat's walls (agent.permit)

    def path(self, p: str) -> Path:
        """A path the model named, made absolute against the session's folder; in a sandbox it must stay inside."""
        if not p:
            raise ToolError("a path is needed")
        if self.sandbox:
            return self.sandbox.host_path(p, self.cwd)
        if p == "/shared" or p.startswith("/shared/"):     # sandbox chats' shared folder, by the name they know it
            from harness.sandbox import SHARED_HOST
            return (SHARED_HOST / p[len("/shared"):].lstrip("/")).resolve()
        q = Path(os.path.expanduser(p))
        return (q if q.is_absolute() else Path(self.cwd) / q).resolve()

    def shown(self, p: Path) -> str:
        """A path as the model should see it."""
        return self.sandbox.inside_path(p) if self.sandbox else str(p)

    def spill(self, text: str, limit: int = 0) -> str:
        """Text for the model: whole when short, else its start and end with the full text saved to a file the model
        can Read or Grep (inside the workspace for a sandbox)."""
        limit = limit or MAX_OUT
        if len(text) <= limit:
            return text
        base = (self.sandbox.root / ".basalt-output") if self.sandbox else (self.session.dir / "output")
        base.mkdir(parents=True, exist_ok=True)
        f = base / f"{self.call_id or 'out'}.txt"
        f.write_text(text)
        head, tail = text[: limit * 2 // 3], text[-limit // 3:]
        lines = text.count("\n") + 1
        return (f"{head}\n\n… [{len(text) - len(head) - len(tail)} characters cut of {lines} lines; the full output is "
                f"saved in {self.shown(f)}: Read it with offset/limit, or Grep it] …\n\n{tail}")

    def live(self, text: str):
        """A piece of output while the tool runs, for the watchers only."""
        self.session.emit("tool_output", {"id": self.call_id, "text": text})


class Tool:
    name = ""
    kind = "read"            # read | edit | exec | meta: what the permission modes look at
    description = ""
    schema: dict = {}

    def declaration(self) -> dict:
        return {"name": self.name, "description": self.description.strip(), "input_schema": self.schema}

    def run(self, ctx: Context, inp: dict) -> Result:
        raise NotImplementedError

    def summary(self, inp: dict) -> str:
        """One line for the UI and the permission prompt."""
        return ""


def cut(text: str, limit: int = MAX_OUT) -> str:
    if len(text) <= limit:
        return text
    head, tail = text[: limit * 2 // 3], text[-limit // 3:]
    return f"{head}\n\n… [{len(text) - len(head) - len(tail)} characters cut] …\n\n{tail}"


def diff(old: str, new: str, path: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"a/{path}", f"b/{path}", n=3))


def schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}
