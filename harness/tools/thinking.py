"""Thinking: the agent sets how hard it thinks from its next step on. Offered to daydreams only (harness/daydream.py):
they start at max to pick an idea, then turn it down to build, and up again when stuck."""
from harness.tools.base import Context, Result, Tool, ToolError, schema

LEVELS = ("low", "medium", "high", "max")


class Thinking(Tool):
    name = "Thinking"
    kind = "meta"
    description = """Set how hard you think before each step, from your next step on: "max" for the hard choices
(picking the idea, a tricky bug), "high" for building, "medium" or "low" for routine steps (writing files you've
planned, rerunning a test). Change it whenever the work changes."""
    schema = schema({"level": {"type": "string", "enum": list(LEVELS)}}, ["level"])

    def summary(self, inp):
        return inp.get("level", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        lv = inp.get("level")
        if lv not in LEVELS:
            raise ToolError(f"level is one of {', '.join(LEVELS)}")
        ctx.session.set(effort=lv)
        return Result(f"Thinking set to {lv} from the next step.")
