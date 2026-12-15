"""Thinking: the agent sets how hard it thinks from its next step on. Offered to daydreams (harness/daydream.py), which
start at max to pick an idea, then turn it down to build; and to chats whose Thinking the user set to Auto, where the
level holds for the rest of this message's turn and the next message starts again at the model's default."""
from harness.tools.base import Context, Result, Tool, ToolError, schema

LEVELS = ("off", "low", "medium", "high", "max")


class Thinking(Tool):
    name = "Thinking"
    kind = "meta"
    description = """You choose how hard you think: this sets your thinking level from your next step on. Judge each new
message from the user before you start on it: a hard problem (a puzzle or proof, maths, a tricky bug, a design or plan
to get right) calls for "max", so call this FIRST, then think; a long run of routine steps (writing files you've
planned, rerunning tests) goes faster on "medium" or "low" ("off" for no thinking at all); "high" is the usual default. Change it again whenever the
work changes, e.g. down once the plan is set, back up when stuck. In a chat it holds until the user's next message.
For a quick question or a simple reply, leave it as it is."""
    schema = schema({"level": {"type": "string", "enum": list(LEVELS)}}, ["level"])

    def summary(self, inp):
        return inp.get("level", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        lv = inp.get("level")
        if lv not in LEVELS:
            raise ToolError(f"level is one of {', '.join(LEVELS)}")
        lv = "none" if lv == "off" else lv
        if ctx.session.meta.get("effort") == "auto":        # a chat on Auto: for this message only
            ctx.session.set(auto_effort=lv, auto_last=lv)
            return Result(f"Thinking set to {lv} from the next step, until the user's next message.")
        ctx.session.set(effort=lv)
        return Result(f"Thinking set to {lv} from the next step.")
