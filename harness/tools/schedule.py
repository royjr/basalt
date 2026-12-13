"""The Schedule tool: the agent proposes a routine (harness/routines.py), saved switched off; the user turns it on from
the card in the chat or from Settings > Routines, so nothing runs on a schedule without their say."""
from __future__ import annotations

from harness.tools.base import Context, Result, Tool, ToolError, schema


class Schedule(Tool):
    name = "Schedule"
    kind = "meta"
    description = """Propose a routine: a prompt that runs by itself on a schedule, each run as a new chat. Use it only when
the user asks for something to happen regularly or later ("every morning", "each hour", "on Friday"). It is saved switched
off; the user turns it on with one click, so tell them that.
prompt: the whole task, self-contained: a run sees nothing of this chat. Say what to check, do and report.
repeat: every (minutes, at least 10), daily, weekdays, weekly (day) or once (date YYYY-MM-DD). time: HH:MM, 24 hour,
this machine's clock (not for every). where: "sandbox" (default) or "folder" for this chat's folder. mode: the run's
permissions, default (asks first), acceptEdits, auto or plan; a run nobody watches can't answer a question, so auto
suits most routines."""
    schema = schema({"name": {"type": "string", "description": "A short title"},
                     "prompt": {"type": "string"},
                     "repeat": {"type": "string", "enum": ["every", "daily", "weekdays", "weekly", "once"]},
                     "minutes": {"type": "integer"}, "time": {"type": "string"},
                     "day": {"type": "string", "enum": ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]},
                     "date": {"type": "string"},
                     "where": {"type": "string", "enum": ["sandbox", "folder"]},
                     "mode": {"type": "string", "enum": ["default", "acceptEdits", "auto", "plan"]}},
                    ["prompt", "repeat"])

    def summary(self, inp):
        return inp.get("name") or (inp.get("prompt") or "")[:60]

    def run(self, ctx: Context, inp: dict) -> Result:
        from harness import routines
        folder = inp.get("where") == "folder"
        if folder and ctx.sandbox:
            raise ToolError("this chat is a sandbox: it has no folder for the routine; use where: sandbox")
        try:
            r = routines.upsert({"name": inp.get("name"), "prompt": inp.get("prompt"), "repeat": inp.get("repeat"),
                                 "minutes": inp.get("minutes"), "time": inp.get("time") or "09:00", "day": inp.get("day"),
                                 "date": inp.get("date"), "sandbox": not folder, "cwd": ctx.agent.cwd if folder else "",
                                 "mode": inp.get("mode") or "auto", "enabled": False, "proposed": True})
        except ValueError as e:
            raise ToolError(str(e)) from None
        return Result(f"Proposed the routine \"{r['name']}\" ({routines.describe(r).lower()}, {'in ' + r['cwd'] if not r['sandbox'] else 'in a sandbox'}, "
                      f"{r['mode']} mode). It is saved switched off: the user turns it on with the button on this card or in "
                      "Settings > Routines. Tell them so.", display={"routine": r["id"]})
