"""The tools the agent offers the model, by name."""
from harness.tools.agentic import (AskUserQuestion, Cd, ExitPlanMode, OpenFile, RenameSession, SessionRead, SessionSearch, Skill,
                                   AgentTool, TodoWrite, Wait, WebFetch, WebSearch, Worktree)
from harness.tools.base import Context, Result, Tool, ToolError
from harness.tools.memory import Memory
from harness.tools.schedule import Schedule
from harness.tools.images import ImageSearch
from harness.tools.browser import Browser
from harness.tools.desktop import Desktop
from harness.tools.files import Edit, Glob, Grep, MultiEdit, Patch, Read, Write
from harness.tools.shell import Bash, BashOutput, KillShell, Procs
from harness.tools.thinking import Thinking

ALL = [Read(), Edit(), MultiEdit(), Patch(), Write(), Glob(), Grep(), Bash(), BashOutput(), KillShell(), Wait(),
       TodoWrite(), AgentTool(), AskUserQuestion(), Skill(), WebFetch(), WebSearch(), Cd(), Worktree(), SessionSearch(),
       SessionRead(), RenameSession(), ExitPlanMode(), OpenFile(), Memory(), Schedule(), ImageSearch(), Browser(), Desktop(), Thinking()]
BY_NAME = {t.name: t for t in ALL}
READ_ONLY = [t for t in ALL if t.kind == "read" or t.name in ("TodoWrite", "WebFetch", "WebSearch", "Skill", "OpenFile")]

__all__ = ["ALL", "BY_NAME", "READ_ONLY", "Context", "Result", "Tool", "ToolError", "Procs"]
