"""The Schedule tool: the agent sets up a routine (harness/routines.py), on from the start; the card in the chat (and
Settings > Routines) turns it off or deletes it. The agent can delete the routines its own chat made, and no others."""
from __future__ import annotations

from harness.tools.base import Context, Result, Tool, ToolError, schema


class Schedule(Tool):
    name = "Schedule"
    kind = "meta"
    description = """Set up a routine: a prompt that runs by itself on a schedule, each run as a new chat. Use it only when
the user asks for something to happen regularly or later ("every morning", "each hour", "on Friday"). It is on as soon as
it is saved; the card in the chat can turn it off or delete it.
action "delete" with id: deletes a routine this chat made (its id is in the result that made it), when the user asks.
prompt: the whole task, self-contained: a run sees nothing of this chat. Say what to check, do and report.
repeat: every (minutes, at least 10), daily, weekdays, weekly (day) or once (date YYYY-MM-DD). time: HH:MM, 24 hour,
this machine's clock (not for every). where: "sandbox" (default) or "folder" for this chat's folder. mode: the run's
permissions, default (asks first), auto or plan; a run nobody watches can't answer a question, so auto
suits most routines."""
    schema = schema({"action": {"type": "string", "enum": ["add", "delete"], "description": "add (default) or delete"},
                     "id": {"type": "string", "description": "for delete: the routine's id"},
                     "name": {"type": "string", "description": "A short title"},
                     "prompt": {"type": "string"},
                     "repeat": {"type": "string", "enum": ["every", "daily", "weekdays", "weekly", "once"]},
                     "minutes": {"type": "integer"}, "time": {"type": "string"},
                     "day": {"type": "string", "enum": ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]},
                     "date": {"type": "string"},
                     "where": {"type": "string", "enum": ["sandbox", "folder"]},
                     "mode": {"type": "string", "enum": ["default", "auto", "plan"]}},
                    [])

    def summary(self, inp):
        if inp.get("action") == "delete":
            return "delete " + (inp.get("id") or "")
        return inp.get("name") or (inp.get("prompt") or "")[:60]

    def run(self, ctx: Context, inp: dict) -> Result:
        from harness import routines
        me = str(getattr(ctx.session, "id", "") or "")
        if inp.get("action") == "delete":
            r = next((x for x in routines.load() if x["id"] == inp.get("id")), None)
            if not r:
                raise ToolError("no routine has that id; it may be deleted already")
            if not me or r.get("chat") != me:
                raise ToolError("this chat did not make that routine; the user can delete it in Settings > Routines")
            routines.remove(r["id"])
            return Result(f"Deleted the routine \"{r['name']}\".", display={"routine": r["id"]})
        if not inp.get("prompt") or not inp.get("repeat"):
            raise ToolError("a routine needs prompt and repeat")
        top = ctx.agent.top.session.meta
        if top.get("routine"):
            raise ToolError("a routine's own chat can't set up routines (one could start another without end); tell the "
                            "user what you'd schedule, and they can add it")
        # one asked for by a walled chat, or by one that has read text trying to instruct it: saved off, the user turns it on
        held = ctx.agent.access[0] != "everything" or bool(top.get("guarded"))
        folder = inp.get("where") == "folder"
        if folder and ctx.sandbox:
            raise ToolError("this chat is a sandbox: it has no folder for the routine; use where: sandbox")
        try:
            r = routines.upsert({"name": inp.get("name"), "prompt": inp.get("prompt"), "repeat": inp.get("repeat"),
                                 "minutes": inp.get("minutes"), "time": inp.get("time") or "09:00", "day": inp.get("day"),
                                 "date": inp.get("date"), "sandbox": not folder, "cwd": ctx.agent.cwd if folder else "",
                                 "mode": inp.get("mode") or "auto", "enabled": not held, "proposed": held, "chat": me})
        except ValueError as e:
            raise ToolError(str(e)) from None
        return Result(f"Set up the routine \"{r['name']}\" (id {r['id']}; {routines.describe(r).lower()}, {'in ' + r['cwd'] if not r['sandbox'] else 'in a sandbox'}, "
                      f"{r['mode']} mode). " + ("It is saved switched off: the user turns it on from its card in the chat (tell them so)."
                      if held else "It is on. The card in the chat can turn it off or delete it."), display={"routine": r["id"]})
