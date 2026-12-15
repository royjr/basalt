"""Thinking: the agent sets how hard it thinks from its next step on. Offered to daydreams (harness/daydream.py), which
start at max to pick an idea, then turn it down to build; and to chats whose Thinking the user set to Auto, where the
level holds for the rest of this message's turn and the next message starts again at the model's default."""
from harness.tools.base import Context, Result, Tool, ToolError, schema

LEVELS = ("low", "medium", "high", "max")


class Thinking(Tool):
    name = "Thinking"
    kind = "meta"
    description = """Set how hard you think before each step, from your next step on: "max" for the hard choices
(picking the idea, a tricky bug), "high" for building, "medium" or "low" for routine steps (writing files you've
planned, rerunning a test). Change it whenever the work changes. In a chat it holds until the user's next message.
Don't call it for a quick reply: only when the work clearly needs more (or less) thought than you're giving it."""
    schema = schema({"level": {"type": "string", "enum": list(LEVELS)}}, ["level"])

    def summary(self, inp):
        return inp.get("level", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        lv = inp.get("level")
        if lv not in LEVELS:
            raise ToolError(f"level is one of {', '.join(LEVELS)}")
        if ctx.session.meta.get("effort") == "auto":        # a chat on Auto: for this message only
            ctx.session.set(auto_effort=lv)
            return Result(f"Thinking set to {lv} from the next step, until the user's next message.")
        ctx.session.set(effort=lv)
        return Result(f"Thinking set to {lv} from the next step.")
