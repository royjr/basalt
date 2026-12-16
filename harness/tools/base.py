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
        q = Path(os.path.expanduser(p))
        if (p == "/sandbox" or p.startswith("/sandbox/")) and not Path("/sandbox").exists() and self.session is not None:
            # a chat that was a sandbox once, its access since widened: /sandbox still means its old workspace
            from harness.sandbox import INSIDE, root_of
            home = root_of(self.session.id)
            if home.is_dir():
                return (home / os.path.relpath(p, INSIDE)).resolve()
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


def check_input(tool, inp: dict) -> dict:
    """The call's arguments checked against the tool's schema before it runs, so a slip gets an error that says exactly
    what to fix instead of failing inside the tool. Plain slips local models make are fixed instead: a number or a
    true/false sent as text. Returns the arguments to run with; raises ToolError naming every problem at once."""
    sc = tool.schema or {}
    props, need = sc.get("properties") or {}, sc.get("required") or []
    if not isinstance(inp, dict):
        raise ToolError(f"{tool.name} takes an object of named arguments, not {type(inp).__name__}")
    out, bad = dict(inp), []
    for k in need:
        if out.get(k) is None:
            bad.append(f"{k} is required")
    for k, v in inp.items():
        spec = props.get(k)
        if spec is None:
            if sc.get("additionalProperties") is False:
                bad.append(f"there is no argument {k}")
            continue
        if v is None:
            out.pop(k)
            continue
        t = spec.get("type")
        if t == "integer" and not (isinstance(v, int) and not isinstance(v, bool)):
            if isinstance(v, float) and v.is_integer():
                out[k] = int(v)
            elif isinstance(v, str) and v.strip().lstrip("-").isdigit():
                out[k] = int(v.strip())
            else:
                bad.append(f"{k} must be a whole number, not {v!r:.60}")
        elif t == "number" and not (isinstance(v, (int, float)) and not isinstance(v, bool)):
            try:
                if not isinstance(v, str):
                    raise ValueError
                out[k] = float(v)
            except ValueError:
                bad.append(f"{k} must be a number, not {v!r:.60}")
        elif t == "boolean" and not isinstance(v, bool):
            if isinstance(v, str) and v.strip().lower() in ("true", "false"):
                out[k] = v.strip().lower() == "true"
            else:
                bad.append(f"{k} must be true or false, not {v!r:.60}")
        elif t == "string" and not isinstance(v, str):
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out[k] = str(v)
            else:
                bad.append(f"{k} must be text, not {type(v).__name__}")
        elif t == "array" and not isinstance(v, list):
            bad.append(f"{k} must be a list, not {type(v).__name__}")
        elif t == "object" and not isinstance(v, dict):
            bad.append(f"{k} must be an object, not {type(v).__name__}")
        if spec.get("enum") and k in out and out[k] not in spec["enum"]:
            bad.append(f"{k} must be one of {', '.join(map(str, spec['enum']))}, not {out[k]!r:.60}")
    if bad:
        raise ToolError(f"{tool.name} was called with bad arguments: {'; '.join(bad)}. Its arguments are: "
                        + ", ".join(f"{k}{'' if k in need else ' (optional)'}" for k in props) + ". Fix them and call it again.")
    return out


def unparsed_hint(raw: str) -> str:
    """What was sent when the arguments were not JSON, and the usual reasons."""
    raw = raw or ""
    return (f"the arguments were not valid JSON, so nothing ran. You sent (first 200 of {len(raw)} characters): "
            f"{raw[:200]}\nCommon causes: a text value without quotes around it, an unescaped quote or backslash inside "
            "a text value (write \\\" and \\\\), or a newline inside a value (write \\n). Send the call again as valid JSON.")
