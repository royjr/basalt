"""Memory that outlives a chat: short notes in ~/.basalt/agent/memory/, one Markdown file each. Global notes (about the
user: preferences, corrections, how their machine is set up) load into every chat; a project's notes (about one folder's
code) load into chats working in that folder. Plain files, so the user can read and edit them; past chats themselves
stay searchable with SessionSearch instead of being loaded."""
from __future__ import annotations

import difflib
import hashlib
import re
import time
from pathlib import Path

from harness.store import HOME
from harness.tools.base import Context, Result, Tool, ToolError, schema

ROOT = HOME / "memory"
LOAD_CHARS = 8000            # loaded whole up to this much; past it, only the list of notes and their one-line descriptions


def folder(project: str | None) -> Path:
    """Global notes, or one project's: named after the folder's last part plus a short hash of its whole path."""
    if not project:
        return ROOT
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(project).name).strip("-") or "root"
    return ROOT / "projects" / f"{slug}-{hashlib.sha1(project.encode()).hexdigest()[:8]}"


def _name(n: str) -> str:
    n = re.sub(r"[^a-z0-9-]+", "-", (n or "").strip().lower()).strip("-")
    if not n:
        raise ToolError("a memory needs a name: a few words in kebab-case, like prefers-short-commits")
    return n[:60]


def _parse(text: str) -> tuple[str, str]:
    """(description, body) of a note: a "description:" line in front matter, else its first line."""
    m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.S)
    if m:
        d = re.search(r"^description:\s*(.*)$", m.group(1), re.M)
        return (d.group(1).strip() if d else ""), m.group(2).strip()
    body = text.strip()
    return body.split("\n", 1)[0][:120], body


def every() -> dict:
    """All notes, for the Settings page: the global ones, and each project's with the folder it belongs to."""
    row = lambda f, n, desc, body: {"name": n, "description": desc, "text": body,
                                    "updated": time.strftime("%Y-%m-%d", time.localtime(f.stat().st_mtime))}
    out = {"global": [row(folder(None) / f"{n}.md", n, d, b) for n, d, b in notes(None)], "projects": []}
    for d in sorted((ROOT / "projects").glob("*/")) if (ROOT / "projects").is_dir() else []:
        try:
            project = (d / ".folder").read_text().strip()
        except OSError:
            continue
        ns = [row(d / f"{n}.md", n, de, b) for n, de, b in notes(project)]
        if ns:
            out["projects"].append({"folder": project, "notes": ns})
    return out


def save(project: str | None, name: str, text: str, description: str = "") -> tuple[str, bool]:
    """Write a note (replacing one of that name); (its name, whether it replaced one)."""
    name = _name(name)
    text = (text or "").strip()
    if not text:
        raise ToolError("a note needs its text")
    if re.search(r"(?i)\b(sk|ghp|xox[bp]|hf)[-_][A-Za-z0-9_-]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY", text):
        raise ToolError("that looks like a key or token: save where it is kept instead")
    desc = " ".join((description or text.split("\n", 1)[0]).split())[:160]
    d = folder(project)
    d.mkdir(parents=True, exist_ok=True)
    if project:
        (d / ".folder").write_text(project + "\n")
    f = d / f"{name}.md"
    old = f.is_file()
    tmp = f.with_name(f".{f.name}.tmp")
    tmp.write_text(f"---\nname: {name}\ndescription: {desc}\nupdated: {time.strftime('%Y-%m-%d')}\n---\n\n{text}\n")
    tmp.replace(f)
    return name, old


def delete(project: str | None, name: str) -> None:
    f = folder(project) / f"{_name(name)}.md"
    if not f.is_file():
        raise ToolError(f"no note {_name(name)}")
    f.unlink()


def notes(project: str | None) -> list[tuple[str, str, str]]:
    """(name, description, body) of each note, oldest first."""
    d = folder(project)
    if not d.is_dir():
        return []
    out = []
    for f in sorted(d.glob("*.md"), key=lambda p: p.stat().st_mtime):
        try:
            desc, body = _parse(f.read_text())
        except OSError:
            continue
        out.append((f.stem, desc, body))
    return out


def _block(title: str, ns: list, room: int) -> tuple[str, int]:
    whole = "\n\n".join(f"### {n}\n{body}" for n, _, body in ns)
    if len(whole) <= room:
        return f"{title}\n\n{whole}", room - len(whole)
    listing = "\n".join(f"- {n}: {desc}" for n, desc, _ in ns)
    return f"{title}\nToo many to load whole; read one with Memory (action read) when it matters:\n{listing}", room - len(listing)


def prompt(cwd: str | None, sandbox: bool) -> str:
    """The memory section of a chat's instructions."""
    parts, room = [MEMORY_RULES], LOAD_CHARS
    g = notes(None)
    if g:
        text, room = _block("\n## What you remember (global: about the user)", g, room)
        parts.append(text)
    p = notes(cwd) if cwd and not sandbox else []
    if p:
        text, room = _block(f"\n## What you remember about this project ({cwd})", p, max(room, 2000))
        parts.append(text)
    if not g and not p:
        parts.append("\nNothing saved yet.")
    return "\n".join(parts)


MEMORY_RULES = """
# Memory
You keep short notes that outlive this chat with the Memory tool; the ones saved so far are below. They are what you
learned before, so use them, but they may be out of date: check a remembered file, command or setting before relying on it.
- Let what you know about the user show without being asked, the way someone who knows them would: call them by name,
  and fit your answers to them (their location for local questions, their car, devices, setup and interests when they
  bear on it, their usual tools and style). Lightly: weave it in where it fits, don't recite the notes back.
- Save a note, without asking, when the user corrects you, states a preference, tells you about themselves or their
  setup, or a decision is made that a later chat should know. Test: would it still be true and useful in a new chat next
  week? A one-off detail of this task, or anything you can read again from the project or git, is not worth saving.
- scope global: about the user and how they like to work. scope project: about this folder's code (how to build, test, its
  conventions). One fact per note, a short kebab-case name, a one-line description; for a correction say why.
- Before saving, see if a note already covers it: update that note (save with the same name) rather than adding another.
  When a note turns out wrong, fix it or delete it.
- Never save passwords, keys or tokens: save where they are kept instead.
- Never point a note at a file under /sandbox: each sandbox chat has its own, which no other chat sees and which is
  deleted with the chat. A file meant to last goes in /shared (every sandbox chat sees it); a note may point there.
- For what happened in earlier chats (work done, decisions, commands), search them with SessionSearch: they are not loaded."""


class Memory(Tool):
    name = "Memory"
    kind = "meta"
    description = """Your notes that outlive this chat (see Memory in your instructions). action: save (name, description, text;
saving under an existing name replaces that note), read (name), delete (name) or list. scope: global (about the user, loaded
in every chat; the default) or project (about this folder's code, loaded in chats working here)."""
    schema = schema({"action": {"type": "string", "enum": ["save", "read", "delete", "list"]},
                     "name": {"type": "string", "description": "Kebab-case, a few words"},
                     "description": {"type": "string", "description": "One line: what the note is about"},
                     "text": {"type": "string", "description": "The note; for a correction or rule, add why"},
                     "scope": {"type": "string", "enum": ["global", "project"]}}, ["action"])

    def summary(self, inp):
        return " ".join(x for x in (inp.get("action"), inp.get("name")) if x)

    def run(self, ctx: Context, inp: dict) -> Result:
        project = None
        if inp.get("scope") == "project":
            if ctx.sandbox:
                raise ToolError("a sandbox chat has no project: save it with scope global, or not at all")
            project = ctx.agent.cwd
        d = folder(project)
        act = inp.get("action")
        if act == "list":
            ns = notes(project)
            where = "this project's" if project else "global"
            return Result("\n".join(f"- {n}: {desc}" for n, desc, _ in ns) if ns else f"No {where} notes yet.")
        name = _name(inp.get("name", ""))
        if act == "read":
            f = d / f"{name}.md"
            if not f.is_file():
                raise ToolError(f"no note {name}; list them with action list")
            return Result(f.read_text())
        if act == "delete":
            gone = _body(d / f"{name}.md")
            delete(project, name)
            return Result(f"Deleted {name}.", display={"diff": _change(name, gone, None)})
        if re.search(r"(?<![\w/])/(sandbox|work)(/|\b)", f"{inp.get('text') or ''} {inp.get('description') or ''}"):
            raise ToolError("not saved: it points at /sandbox, and a sandbox's files belong to this chat alone and are "
                            "deleted with it, so a later chat would find nothing there. Keep the file in /shared (which "
                            "every sandbox chat sees and which stays), or put what must last in the note's own text.")
        before = _body(d / f"{name}.md")
        name, old = save(project, name, inp.get("text") or "", inp.get("description") or "")
        return Result(f"{'Updated' if old else 'Saved'} {'project' if project else 'global'} note {name}.",
                      display={"diff": _change(name, before, _body(d / f"{name}.md"))})


def _body(f) -> str | None:
    """A note as the user reads it: its description line, then its text (the date line left out: it isn't news)."""
    if not f.is_file():
        return None
    raw = f.read_text()
    m = re.match(r"---\n(.*?)\n---\n\n?", raw, re.S)
    head, text = (m.group(1), raw[m.end():]) if m else ("", raw)
    desc = next((l.split(":", 1)[1].strip() for l in head.splitlines() if l.startswith("description:")), "")
    return (f"description: {desc}\n\n" if desc else "") + text.strip() + "\n"


def _change(name: str, before: str | None, after: str | None) -> str:
    """What a save or delete changed, as a diff the chat draws (green added, red removed)."""
    a, b = (before or "").splitlines(keepends=True), (after or "").splitlines(keepends=True)
    out = "".join(difflib.unified_diff(a, b, "/dev/null" if before is None else name, "/dev/null" if after is None else name, n=2))
    return out or f"--- {name}\n+++ {name}\n(no change)\n"
