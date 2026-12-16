"""Reading, writing and editing files, and finding them.

Edits are forgiving where a model slips and strict where it matters: old_string is matched exactly first, then with
typographic look-alikes (curly quotes, dashes, odd spaces) folded, then line by line ignoring trailing whitespace; the
file's line endings (CRLF) and BOM are kept; a miss says what is closest, or that the edit seems applied already."""
from __future__ import annotations

import base64
import difflib
import hashlib
import fnmatch
import functools
import os
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path

from xml.etree import ElementTree as ET

from harness import store
from harness.tools import office
from harness.tools.base import Context, Result, Tool, ToolError, diff, schema

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache", ".ruff_cache",
             ".next", ".cache", ".tox", ".gradle", ".idea"}
MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
MAX_LINES, MAX_BYTES, LONG_LINE = 2000, 50_000, 2000


# ---------- reading ----------

def _decode(data: bytes, p: Path, ctx: Context) -> str:
    if b"\0" in data[:8000]:
        raise ToolError(f"{ctx.shown(p)} is a binary file; inspect it with Bash (file, xxd, strings) if needed")
    return data.decode("utf-8", "replace")


def _suggest(p: Path, ctx: Context) -> str:
    """For a path that is not there: the likeliest files the model meant, and the nearest folder that exists."""
    parent = p.parent
    while not parent.exists() and parent != parent.parent:
        parent = parent.parent
    if parent != p.parent:
        try:
            near = sorted(x.name + ("/" if x.is_dir() else "") for x in parent.iterdir())[:30]
        except OSError:
            near = []
        return (f"; the folder {ctx.shown(p.parent)} does not exist either. The nearest that does is {ctx.shown(parent)}"
                + (f", which holds: {', '.join(near)}" if near else ""))
    try:
        names = [x.name for x in parent.iterdir()]
    except OSError:
        return ""
    want, stem = p.name.lower(), p.stem.lower()
    ranked = [n for n in names if n.lower() == want]
    ranked += [n for n in names if Path(n).stem.lower() == stem and n not in ranked]
    ranked += [n for n in names if (want in n.lower() or n.lower() in want) and n not in ranked]
    ranked += [n for n in difflib.get_close_matches(p.name, names, n=3, cutoff=0.7) if n not in ranked]
    return f". Did you mean: {', '.join(ctx.shown(parent / n) for n in ranked[:3])}?" if ranked else ""


def _listing(p: Path, ctx: Context, offset: int, limit: int) -> Result:
    try:
        items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    except OSError as e:
        raise ToolError(f"cannot list {ctx.shown(p)}: {e.strerror}")
    rows = [x.name + ("/" if x.is_dir() else "") for x in items]
    part = rows[offset - 1:offset - 1 + limit]
    text = f"{ctx.shown(p)}/ ({len(rows)} entries)\n" + "\n".join(part)
    if offset - 1 + limit < len(rows):
        text += f"\n[more entries: continue with offset {offset + len(part)}]"
    return Result(text, display={"dir": ctx.shown(p), "count": len(rows)})


class Read(Tool):
    name = "Read"
    description = """Read a file or list a folder. Text comes back with line numbers (number, tab, line): copy text for
Edit without them. A page is at most 2000 lines or 50 KB; continue with offset when it says so. Images (png, jpg, gif,
webp) come back as the image; a PDF as its text. Spreadsheets (xlsx, xls, ods) come back as every sheet, one row a
line with cells split by tabs under the column letters; documents (docx, doc, odt, rtf) and slides (pptx, ppt) as
their text; a long one opens as an overview (each sheet's first rows) and its whole text is saved as a plain file to
Grep or read parts of. A folder lists its entries, folders first. Call Read several times in
one reply to read several files at once. Read a file before you Edit or Write it."""
    schema = schema({"file_path": {"type": "string", "description": "The file or folder, absolute or relative to the working folder"},
                     "offset": {"type": "integer", "description": "The first line to read, from 1"},
                     "limit": {"type": "integer", "description": "How many lines (default and at most 2000)"}}, ["file_path"])

    def summary(self, inp):
        return inp.get("file_path", "") + (f"  from line {inp['offset']}" if inp.get("offset") else "")

    def run(self, ctx: Context, inp: dict) -> Result:
        p = ctx.path(inp["file_path"])
        offset = max(1, int(inp.get("offset") or 1))
        limit = min(max(1, int(inp.get("limit") or MAX_LINES)), MAX_LINES)
        if p.is_dir():
            return _listing(p, ctx, offset, limit)
        if not p.exists():
            alt = _normalized_sibling(p)
            if alt is None:
                raise ToolError(f"no file {ctx.shown(p)}{_suggest(p, ctx)}")
            p = alt
        suffix = p.suffix.lower()
        if suffix in MEDIA:
            data = p.read_bytes()
            if len(data) > 20_000_000:
                raise ToolError("the image is over 20 MB")
            ctx.agent.read_files[str(p)] = p.stat().st_mtime
            return Result([{"type": "image", "source": {"type": "base64", "media_type": MEDIA[suffix],
                                                         "data": base64.b64encode(data).decode()}},
                           {"type": "text", "text": f"Image {ctx.shown(p)} read ({len(data) // 1024} kB)."}],
                          display={"image": ctx.shown(p)})
        if suffix == ".pdf":
            return self._pdf(ctx, p, offset, limit)
        if suffix in office.KINDS:
            try:
                rows = office.lines(p)
            except (office.OfficeError, OSError, ET.ParseError, subprocess.TimeoutExpired) as e:
                raise ToolError(f"cannot read {ctx.shown(p)}: {e}")
            if len(rows) <= OVERVIEW_OVER:
                return _paged(rows, offset, limit, {"office": ctx.shown(p)}, "lines")
            copy = _text_copy(ctx, p, rows)
            note = (f"[The whole text is saved as {ctx.shown(copy)}, line for line as numbered here: Grep it for what you "
                    f"need, Read it with offset/limit, or use sed -n, awk, head or tail on it in Bash, rather than paging "
                    f"through it all. For sums or filters, script over that file or the original."
                    + (" There, a sheet's row is its row number, a tab, then its cells: column A is field 2 for awk -F'\\t'."
                       if any(l.startswith("## Sheet ") for l in rows[:50]) else "") + "]")
            if inp.get("offset") or inp.get("limit"):
                r = _paged(rows, offset, limit, {"office": ctx.shown(p)}, "lines")
                r.content += "\n" + note
                return r
            return Result(_overview(rows) + f"\n\n[{len(rows)} lines in all; this is an overview.] " + note,
                          display={"office": ctx.shown(p), "overview": True})
        mtime, key = p.stat().st_mtime, (str(p), offset, limit)
        seen = getattr(ctx.agent, "shown_reads", {}).get(key)
        if seen and seen[0] == mtime and _still_in_context(ctx.session, seen[1]):
            ctx.agent.read_files[str(p)] = mtime
            return Result(f"{ctx.shown(p)} has not changed since you read these same lines earlier in this chat, so they are "
                          "not sent again: that earlier Read's result still holds. Use it.",
                          display={"unchanged": True, "saved": p.stat().st_size})   # bytes not sent again (harness/usage.py)
        text = _decode(p.read_bytes(), p, ctx)
        ctx.agent.read_files[str(p)] = mtime
        if hasattr(ctx.agent, "shown_reads"):
            ctx.agent.shown_reads[key] = (mtime, len(ctx.session.events))
        lines = text.splitlines()
        if not lines:
            return Result(f"({ctx.shown(p)} is empty)", display={"lines": 0})
        if offset > len(lines):
            raise ToolError(f"offset {offset} is past the end: {ctx.shown(p)} has {len(lines)} lines")
        out, size, i = [], 0, offset - 1
        while i < len(lines) and len(out) < limit:
            line = lines[i]
            if len(line) > LONG_LINE:
                line = line[:LONG_LINE] + f" … [line cut: {len(lines[i])} characters]"
            if size + len(line) > MAX_BYTES and out:
                break
            out.append(f"{i + 1:>6}\t{line}")
            size += len(line) + 8
            i += 1
        body = "\n".join(out)
        if i < len(lines):
            body += f"\n\n[showing lines {offset}-{i} of {len(lines)}; continue with offset {i + 1}]"
        return Result(body, display={"lines": len(out), "of": len(lines), "from": offset})

    def _pdf(self, ctx, p, offset, limit):
        tool = shutil.which("pdftotext")
        if not tool:
            raise ToolError("reading PDFs needs pdftotext (poppler-utils), which is not installed")
        r = subprocess.run([tool, "-layout", str(p), "-"], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise ToolError(r.stderr.strip() or "pdftotext failed")
        return _paged(r.stdout.splitlines(), offset, limit, {"pdf": ctx.shown(p)}, "lines")


OVERVIEW_OVER = 400        # an office file longer than this opens as an overview


def _text_copy(ctx: Context, p: Path, rows: list[str]) -> Path:
    """The office file as plain text, where the chat's commands can grep it too: the sandbox, or the chat's own
    folder (writable whatever its project), under .basalt-output. Kept while the file is unchanged."""
    base = (ctx.sandbox.root if ctx.sandbox else
            store.HOME / "sandboxes" / (ctx.session.meta.get("parent") or ctx.session.id)) / ".basalt-output"
    base.mkdir(parents=True, exist_ok=True)
    tag = hashlib.sha1(f"{p}:{p.stat().st_mtime_ns}".encode()).hexdigest()[:8]
    f = base / f"{p.stem[:80]}.{tag}.txt"
    if not f.exists():
        f.write_text("\n".join(rows) + "\n")
    return f


def _overview(rows: list[str]) -> str:
    """The start of each sheet (its column letters and first rows) or slide; for a document, its first lines."""
    keep = set(range(min(3, len(rows))))
    starts = [i for i, l in enumerate(rows) if l.startswith(("## Sheet ", "## Slide "))]
    if starts:
        per = 8 if len(starts) <= 15 else 4
        for i in starts:
            keep.update(range(i, min(i + per, len(rows))))
    else:
        keep.update(range(min(150, len(rows))))
    out, last = [], -1
    for i in sorted(keep):
        if i != last + 1:
            out.append("   …")
        line = rows[i] if len(rows[i]) <= LONG_LINE else rows[i][:LONG_LINE] + " … [line cut]"
        out.append(f"{i + 1:>6}\t{line}")
        last = i
    return "\n".join(out)


def _paged(lines: list[str], offset: int, limit: int, display: dict, unit: str) -> Result:
    """Numbered lines from offset, at most limit of them and about MAX_BYTES, saying how to go on."""
    if offset > max(1, len(lines)):
        raise ToolError(f"offset {offset} is past the end: there are {len(lines)} {unit}")
    out, size, i = [], 0, offset - 1
    while i < len(lines) and len(out) < limit:
        line = lines[i] if len(lines[i]) <= LONG_LINE else lines[i][:LONG_LINE] + " … [line cut]"
        if size + len(line) > MAX_BYTES and out:
            break
        out.append(f"{i + 1:>6}\t{line}")
        size += len(line) + 8
        i += 1
    more = f"\n\n[{unit} {offset}-{i} of {len(lines)}; continue with offset {i + 1}]" if i < len(lines) else ""
    return Result("\n".join(out) + more, display=display)


def _fold(s: str) -> str:
    """Typographic look-alikes folded to plain ASCII, keeping the length the same character for character."""
    return s.translate(FOLD)


FOLD = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "“": '"', "”": '"',
                      "„": '"', "′": "'", "″": '"', "‐": "-", "‑": "-", "‒": "-",
                      "–": "-", "—": "-", "−": "-", " ": " ", " ": " ", " ": " ",
                      " ": " ", " ": " ", "　": " "})


def _normalized_sibling(p: Path) -> Path | None:
    """The one file in the folder whose name matches after Unicode and look-alike folding (a model's "typo")."""
    try:
        want = _fold(unicodedata.normalize("NFC", p.name))
        hits = [x for x in p.parent.iterdir() if _fold(unicodedata.normalize("NFC", x.name)) == want]
    except OSError:
        return None
    return hits[0] if len(hits) == 1 else None


# ---------- writing and editing ----------

def _still_in_context(session, at: int) -> bool:
    """Whether what was logged from event `at` on still reaches the model: no compaction has summarized it away since."""
    evs = session.events
    return not any(evs[i]["kind"] == "compact" for i in range(min(at, len(evs)), len(evs)))


FILE_TOOLS = ("Read", "Write", "Edit", "MultiEdit")


def _seen_in_chat(ctx: Context, p: Path) -> float | None:
    """When this chat last read or wrote p, from its log (since the last compaction): what read_files knew before the
    agent restarted, which empties it. None when it never did."""
    evs, start = ctx.session.events, 0
    for i in range(len(evs) - 1, -1, -1):
        if evs[i]["kind"] == "compact":
            start = i
            break
    calls, last = {}, None
    for e in evs[start:]:
        if e["kind"] == "assistant":
            for b in e.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in FILE_TOOLS:
                    calls[b.get("id")] = (b.get("input") or {}).get("file_path")
        elif e["kind"] == "tool_result" and e.get("name") in FILE_TOOLS and not e.get("is_error"):
            fp = calls.get(e.get("tool_use_id"))
            try:
                if fp and ctx.path(fp) == p:
                    last = e.get("t")
            except ToolError:
                pass
    return last


def _check_read(ctx: Context, p: Path):
    seen = ctx.agent.read_files.get(str(p))
    if seen is None:
        at = _seen_in_chat(ctx, p)                  # read or written before a restart: still counts, if unchanged since
        if at is not None and p.stat().st_mtime <= at:   # its result is logged after the file was saved
            ctx.agent.read_files[str(p)] = seen = p.stat().st_mtime
            return
        raise ToolError(f"read {ctx.shown(p)} with Read before changing it")
    if p.stat().st_mtime > seen + 1e-6:
        raise ToolError(f"{ctx.shown(p)} changed since you last read it (by the user or a command); Read it again first")


def _load(p: Path, ctx: Context) -> tuple[str, str, bool]:
    """The file as LF text, its line ending, and whether it had a BOM."""
    raw = _decode(p.read_bytes(), p, ctx)
    bom = raw.startswith("﻿")
    raw = raw.removeprefix("﻿")
    nl = "\r\n" if raw.count("\r\n") > raw.count("\n") / 2 and "\r\n" in raw else "\n"
    return raw.replace("\r\n", "\n"), nl, bom


def _save(p: Path, text: str, nl: str, bom: bool):
    if nl != "\n":
        text = text.replace("\n", nl)
    p.write_text(("﻿" if bom else "") + text, newline="")


def _find(text: str, old: str) -> list[tuple[int, int]]:
    """Where old is in text, as (start, end) spans: exact; else with look-alikes folded; else line by line ignoring
    trailing whitespace (and the indentation of a block that is consistently shifted)."""
    spans = [(m.start(), m.start() + len(old)) for m in re.finditer(re.escape(old), text)]
    if spans:
        return spans
    ft, fo = _fold(text), _fold(old)
    spans = [(m.start(), m.start() + len(fo)) for m in re.finditer(re.escape(fo), ft)]
    if spans:
        return spans
    want = [l.rstrip() for l in old.strip("\n").split("\n")]
    if not any(want):
        return []
    lines = text.split("\n")
    starts, pos = [], 0
    for l in lines:
        starts.append(pos)
        pos += len(l) + 1
    n = len(want)
    for strip in (str.rstrip, str.strip):
        w = [strip(_fold(x)) for x in want]
        found = []
        for i in range(len(lines) - n + 1):
            if all(strip(_fold(lines[i + k])) == w[k] for k in range(n)):
                end = starts[i + n - 1] + len(lines[i + n - 1])
                found.append((starts[i], end))
        if found:
            return found
    return []


def _closest(text: str, old: str) -> str:
    """The stretch of the file most like the missing text, numbered, to copy from."""
    want = [l.strip() for l in old.strip("\n").split("\n") if l.strip()]
    lines = text.split("\n")
    if not want or not lines:
        return ""
    votes: dict[int, int] = {}
    stripped = [l.strip() for l in lines]
    for k, w in enumerate(want):
        for i, l in enumerate(stripped):
            if l and (l == w or (len(w) > 8 and difflib.SequenceMatcher(None, l, w).quick_ratio() > 0.85
                                 and difflib.SequenceMatcher(None, l, w).ratio() > 0.85)):
                votes[i - k] = votes.get(i - k, 0) + 1
    if not votes:
        return _closest_inside(lines, want)
    start, n = max(votes.items(), key=lambda kv: kv[1])
    if n < max(1, len(want) // 2):
        return ""
    a, b = max(0, start - 1), min(len(lines), start + len(want) + 1)
    return "\n".join(f"{j + 1:>6}\t{lines[j]}" for j in range(a, min(b, a + 12)))


def _closest_inside(lines: list[str], want: list[str]) -> str:
    """A short missing text that is part of a long line (a sentence in a paragraph, a value in minified code): whole
    lines never score close to it, so the line holding most of it is found instead, and the stretch of it that lines up
    with the missing text is shown, exactly as it is in the file."""
    w = max(want, key=len)
    if len(w) < 12:
        return ""
    best = (0.0, -1, 0)                               # (how alike, line, where in the line it lines up)
    for i, l in enumerate(lines):
        if len(l) < len(w) // 2:
            continue
        m = difflib.SequenceMatcher(None, l, w, autojunk=False).find_longest_match(0, len(l), 0, len(w))
        if m.size < 6:
            continue
        at = max(0, m.a - m.b)                        # the missing text laid over the line where its longest piece is
        r = difflib.SequenceMatcher(None, l[at:at + len(w)], w, autojunk=False).ratio()
        if r > best[0]:
            best = (r, i, at)
    r, i, at = best
    if i < 0 or r < 0.6:
        return ""
    line = lines[i]
    a, b = max(0, at - 30), min(len(line), at + len(w) + 30)
    bit = ("…" if a else "") + line[a:b] + ("…" if b < len(line) else "")
    return f"{i + 1:>6}\t{bit}" + ("\n(part of a longer line: copy only the part you need)" if a or b < len(line) else "")


def apply_edit(text: str, old: str, new: str, replace_all: bool, where: str) -> tuple[str, int]:
    if old == new:
        raise ToolError("old_string and new_string are the same; nothing to change")
    old, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    spans = _find(text, old)
    if not spans:
        msg = f"old_string was not found in {where}"
        if len(new) >= 20 and new in text:
            raise ToolError(msg + ". new_string is already there, so this edit may be applied already")
        near = _closest(text, old)
        raise ToolError(msg + (f". The closest lines in the file:\n{near}\nCopy the text exactly from these lines"
                               if near else "; Read the file again and copy the text exactly (without line numbers)"))
    if len(spans) > 1 and not replace_all:
        lines = [text.count("\n", 0, s) + 1 for s, _ in spans[:8]]
        raise ToolError(f"old_string occurs {len(spans)} times in {where} (lines {', '.join(map(str, lines))}); add "
                        "surrounding lines to make it unique, or set replace_all to change every one")
    for s, e in reversed(spans):
        text = text[:s] + new + text[e:]
    return text, len(spans)


class Write(Tool):
    name = "Write"
    kind = "edit"
    description = """Write a whole file: create it (with its folders) or replace it. To change part of a file use Edit.
An existing file must be Read first. Don't create documentation or README files unless asked."""
    schema = schema({"file_path": {"type": "string"}, "content": {"type": "string"}}, ["file_path", "content"])

    def summary(self, inp):
        return inp.get("file_path", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        p = ctx.path(inp["file_path"])
        old, nl, bom = "", "\n", False
        if p.exists():
            if p.is_dir():
                raise ToolError(f"{ctx.shown(p)} is a folder")
            _check_read(ctx, p)
            old, nl, bom = _load(p, ctx)
        p.parent.mkdir(parents=True, exist_ok=True)
        content = inp["content"].replace("\r\n", "\n")
        _save(p, content, nl, bom)
        ctx.agent.read_files[str(p)] = p.stat().st_mtime
        verb = "Wrote" if old else "Created"
        return Result(f"{verb} {ctx.shown(p)} ({content.count(chr(10)) + (not content.endswith(chr(10)))} lines)",
                      display={"diff": diff(old, content, ctx.shown(p)), "path": ctx.shown(p), "created": not old})


class Edit(Tool):
    name = "Edit"
    kind = "edit"
    description = """Replace text in a file. old_string is the text to change, copied from Read without the line-number
prefix, with enough surrounding lines to be unique; it must occur once unless replace_all is true. Small slips in
quotes, dashes or trailing spaces are tolerated; indentation of new_string is yours to get right. Read the file first.
To create a file, use Write. Several Edit calls on one file in one reply apply in order; prefer MultiEdit for that."""
    schema = schema({"file_path": {"type": "string"},
                     "old_string": {"type": "string", "description": "The text to replace"},
                     "new_string": {"type": "string", "description": "The text to put in its place"},
                     "replace_all": {"type": "boolean", "description": "Replace every occurrence (default false)"}},
                    ["file_path", "old_string", "new_string"])

    def summary(self, inp):
        return inp.get("file_path", "")

    def run(self, ctx: Context, inp: dict) -> Result:
        p = ctx.path(inp["file_path"])
        if not p.is_file():
            if inp["old_string"] == "":
                return Write().run(ctx, {"file_path": inp["file_path"], "content": inp["new_string"]})
            raise ToolError(f"no file {ctx.shown(p)}{_suggest(p, ctx)}")
        if inp["old_string"] == "":
            raise ToolError("old_string is empty; to replace the whole file use Write")
        _check_read(ctx, p)
        text, nl, bom = _load(p, ctx)
        new, n = apply_edit(text, inp["old_string"], inp["new_string"], bool(inp.get("replace_all")), ctx.shown(p))
        _save(p, new, nl, bom)
        ctx.agent.read_files[str(p)] = p.stat().st_mtime
        return Result(f"Edited {ctx.shown(p)}" + (f" ({n} replacements)" if n > 1 else ""),
                      display={"diff": diff(text, new, ctx.shown(p)), "path": ctx.shown(p)})


class MultiEdit(Tool):
    name = "MultiEdit"
    kind = "edit"
    description = """Several edits to one file, applied in order, all or none: each works like Edit on the result of the
ones before. Use it for more than one change to the same file."""
    schema = schema({"file_path": {"type": "string"},
                     "edits": {"type": "array", "minItems": 1, "items": {"type": "object", "additionalProperties": False,
                               "properties": {"old_string": {"type": "string"}, "new_string": {"type": "string"},
                                              "replace_all": {"type": "boolean"}},
                               "required": ["old_string", "new_string"]}}}, ["file_path", "edits"])

    def summary(self, inp):
        return f"{inp.get('file_path', '')}  ({len(inp.get('edits') or [])} edits)"

    def run(self, ctx: Context, inp: dict) -> Result:
        p = ctx.path(inp["file_path"])
        if not p.is_file():
            raise ToolError(f"no file {ctx.shown(p)}{_suggest(p, ctx)}")
        _check_read(ctx, p)
        text, nl, bom = _load(p, ctx)
        new = text
        for i, e in enumerate(inp["edits"], 1):
            try:
                new, _ = apply_edit(new, e["old_string"], e["new_string"], bool(e.get("replace_all")), ctx.shown(p))
            except ToolError as x:
                raise ToolError(f"edit {i} of {len(inp['edits'])}: {x}. Nothing was changed")
        _save(p, new, nl, bom)
        ctx.agent.read_files[str(p)] = p.stat().st_mtime
        return Result(f"Edited {ctx.shown(p)} ({len(inp['edits'])} edits)",
                      display={"diff": diff(text, new, ctx.shown(p)), "path": ctx.shown(p)})


# ---------- patches ----------

class Patch(Tool):
    name = "ApplyPatch"
    kind = "edit"
    description = """Change several files at once with a patch: add, delete, update and move files in one call.
Format:
*** Begin Patch
*** Add File: path/new.py
+every line of the new file, each prefixed with +
*** Delete File: path/old.py
*** Update File: path/file.py
*** Move to: path/renamed.py        (optional)
@@ a line just above the change, to find the place (optional)
 an unchanged context line (prefixed with one space)
-a line to remove
+a line to add
*** End of File                      (optional: the hunk is at the end of the file)
*** End Patch
Give about 3 context lines around each change; several @@ hunks per file are fine. Files to update must be Read first."""
    schema = schema({"patch": {"type": "string", "description": "The whole patch, from *** Begin Patch to *** End Patch"}}, ["patch"])

    def summary(self, inp):
        files = re.findall(r"^\*\*\* (?:Add|Delete|Update) File: (.+)$", inp.get("patch", ""), re.M)
        return ", ".join(files[:4]) + (f" +{len(files) - 4}" if len(files) > 4 else "")

    def run(self, ctx: Context, inp: dict) -> Result:
        ops = parse_patch(inp["patch"])
        plans, diffs = [], []
        for op in ops:                                  # everything is worked out before anything is written
            p = ctx.path(op["path"])
            if op["kind"] == "add":
                if p.exists():
                    raise ToolError(f"Add File: {ctx.shown(p)} exists already; use Update File")
                plans.append(("write", p, op["text"], "\n", False, None))
                diffs.append(diff("", op["text"], ctx.shown(p)))
                continue
            if not p.is_file():
                raise ToolError(f"{op['kind'].title()} File: no file {ctx.shown(p)}{_suggest(p, ctx)}")
            _check_read(ctx, p)
            text, nl, bom = _load(p, ctx)
            if op["kind"] == "delete":
                plans.append(("delete", p, None, nl, bom, None))
                diffs.append(diff(text, "", ctx.shown(p)))
                continue
            new = apply_hunks(text, op["hunks"], ctx.shown(p))
            dest = ctx.path(op["move"]) if op.get("move") else None
            plans.append(("write", p, new, nl, bom, dest))
            diffs.append(diff(text, new, ctx.shown(dest or p)))
        done, added = [], {ctx.path(o["path"]) for o in ops if o["kind"] == "add"}
        for kind, p, text, nl, bom, dest in plans:
            try:
                if kind == "delete":
                    p.unlink()
                    done.append(f"D {ctx.shown(p)}")
                    continue
                target = dest or p
                target.parent.mkdir(parents=True, exist_ok=True)
                _save(target, text, nl, bom)
                ctx.agent.read_files[str(target)] = target.stat().st_mtime
                if dest and dest.resolve() != p.resolve():
                    p.unlink()
                    done.append(f"R {ctx.shown(p)} -> {ctx.shown(dest)}")
                else:
                    done.append(f"{'A' if p in added else 'M'} {ctx.shown(target)}")
            except OSError as e:
                raise ToolError(f"failed at {ctx.shown(p)}: {e}. Completed before the failure: {', '.join(done) or 'nothing'}")
        lines = done
        return Result("Applied. Files changed:\n" + "\n".join(lines),
                      display={"diff": "\n".join(diffs), "files": lines})


def parse_patch(patch: str) -> list[dict]:
    text = patch.replace("\r\n", "\n").strip()
    m = re.search(r"\*\*\* Begin Patch\n(.*?)\n?\*\*\* End Patch", text, re.S)
    if not m:
        raise ToolError("the patch must start with '*** Begin Patch' and end with '*** End Patch'")
    lines = m.group(1).split("\n")
    ops, i = [], 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        hm = re.match(r"\*\*\* (Add|Delete|Update) File: (.+)$", line)
        if not hm:
            raise ToolError(f"patch line {i + 1}: expected '*** Add File:', '*** Delete File:' or '*** Update File:', got {line!r}")
        kind, path = hm.group(1).lower(), hm.group(2).strip()
        i += 1
        if kind == "add":
            body = []
            while i < len(lines) and not lines[i].startswith("*** "):
                if not lines[i].startswith("+") and lines[i]:
                    raise ToolError(f"patch line {i + 1}: every line of an added file starts with +")
                body.append(lines[i][1:])
                i += 1
            ops.append({"kind": "add", "path": path, "text": "\n".join(body) + "\n"})
        elif kind == "delete":
            ops.append({"kind": "delete", "path": path})
        else:
            op = {"kind": "update", "path": path, "hunks": []}
            if i < len(lines) and lines[i].startswith("*** Move to: "):
                op["move"] = lines[i][len("*** Move to: "):].strip()
                i += 1
            hunk = None
            while i < len(lines) and not re.match(r"\*\*\* (Add|Delete|Update) File: ", lines[i]):
                l = lines[i]
                if l.startswith("@@"):
                    hunk = {"anchor": l[2:].strip(), "old": [], "new": [], "eof": False}
                    op["hunks"].append(hunk)
                elif l == "*** End of File":
                    if hunk:
                        hunk["eof"] = True
                else:
                    if hunk is None:
                        hunk = {"anchor": "", "old": [], "new": [], "eof": False}
                        op["hunks"].append(hunk)
                    tag, body = (l[:1], l[1:]) if l else (" ", "")
                    if tag == " ":
                        hunk["old"].append(body)
                        hunk["new"].append(body)
                    elif tag == "-":
                        hunk["old"].append(body)
                    elif tag == "+":
                        hunk["new"].append(body)
                    else:
                        raise ToolError(f"patch line {i + 1}: a hunk line starts with ' ', '-' or '+', got {l!r}")
                i += 1
            if not op["hunks"] and not op.get("move"):
                raise ToolError(f"Update File: {path} has no changes")
            ops.append(op)
    if not ops:
        raise ToolError("the patch changes nothing")
    return ops


def _seek(lines: list[str], want: list[str], start: int, eof: bool) -> int:
    if not want:
        return len(lines) if eof else start
    n = len(want)
    for norm in (lambda s: s, str.rstrip, str.strip, lambda s: _fold(unicodedata.normalize("NFC", s)).strip()):
        w = [norm(x) for x in want]
        rng = [len(lines) - n] if eof else range(start, len(lines) - n + 1)
        for i in rng:
            if i >= 0 and all(norm(lines[i + k]) == w[k] for k in range(n)):
                return i
    return -1


def apply_hunks(text: str, hunks: list[dict], where: str) -> str:
    lines = text.split("\n")
    trailing = lines and lines[-1] == ""
    if trailing:
        lines = lines[:-1]
    pos = 0
    for h in hunks:
        if h["anchor"]:
            a = _seek(lines, [h["anchor"]], pos, False)
            if a < 0:
                raise ToolError(f"{where}: could not find the @@ line {h['anchor']!r}")
            pos = a + 1 if h["anchor"] not in h["old"][:1] else a
        old, new = h["old"], h["new"]
        at = _seek(lines, old, pos, h["eof"])
        if at < 0 and old and old[-1] == "":
            old, new = old[:-1], new[:-1] if new and new[-1] == "" else new
            at = _seek(lines, old, pos, h["eof"])
        if at < 0:
            raise ToolError(f"{where}: could not find these lines (Read the file and fix the context):\n" + "\n".join(old[:12]))
        lines[at:at + len(old)] = new
        pos = at + len(new)
    return "\n".join(lines) + ("\n" if trailing else "")


# ---------- finding ----------

def _git_files(root: Path, hidden: bool, skip=None) -> list[Path] | None:
    """The files git would show (tracked and untracked, without the ignored), when root is in a repository."""
    try:
        r = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root,
                           capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode:
        return None
    out = []
    for rel in r.stdout.decode("utf-8", "replace").split("\0"):
        if rel and (hidden or not any(part.startswith(".") for part in rel.split("/"))):
            f = root / rel
            if f.is_file() and not (skip and skip(str(f))):
                out.append(f)
    return out


def _hide(ctx):
    """On the Read and Folders steps, keys and other secrets stay out of searches too (harness/access.py)."""
    from harness import access
    a = getattr(ctx, "agent", None)
    return access.secret if a is not None and a.access[0] in ("read", "folders") else None


def _walk(root: Path, hidden: bool = False, skip=None, pat: str = ""):
    """pat: a Glob pattern with folders in it, whose leading folder names (up to any **) are the only folders worth going
    into, and with no ** no deeper than it reaches: a pattern such as python3*/http/server.py under /usr/lib looks in a
    handful of folders rather than walking tens of thousands of files."""
    segs = pat.split("/") if "/" in pat else []
    fixed = next((i for i, x in enumerate(segs) if "**" in x), len(segs))
    deep = bool(segs) and fixed == len(segs)            # no **: files sit exactly len(segs) - 1 folders down
    base = len(root.parts)
    for d, dirs, files in os.walk(root):
        k = len(Path(d).parts) - base
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS and (hidden or not x.startswith("."))
                         and not (skip and skip(os.path.join(d, x)))
                         and (k >= fixed or fnmatch.fnmatchcase(x, segs[k]))
                         and not (deep and k >= len(segs) - 1))
        if deep and k != len(segs) - 1:
            continue
        for f in files:
            if (hidden or not f.startswith(".")) and not (skip and skip(os.path.join(d, f))):
                yield Path(d) / f


def files_under(root: Path, hidden: bool = False, skip=None, pat: str = ""):
    """skip: a path to leave out, folder or file (the hidden ones on a walled chat: harness/access.py). pat: a Glob
    pattern, to leave out folders it can't match (_walk)."""
    if skip and skip(str(root)):
        return []
    got = _git_files(root, hidden, skip)
    return got if got is not None else _walk(root, hidden, skip, pat)


def _match(rel: str, name: str, pat: str) -> bool:
    if "/" not in pat:
        return fnmatch.fnmatch(name, pat)
    rx = _glob_rx(pat)
    return bool(rx.fullmatch(rel))


@functools.lru_cache(maxsize=64)
def _glob_rx(pat: str) -> re.Pattern:
    out, i = "", 0
    while i < len(pat):
        c = pat[i]
        if pat.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pat.startswith("**", i):
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        elif c == "{":
            j = pat.find("}", i)
            if j < 0:
                out += re.escape(c)
                i += 1
            else:
                out += "(?:" + "|".join(re.escape(x).replace(r"\*", "[^/]*") for x in pat[i + 1:j].split(",")) + ")"
                i = j + 1
        elif c == "[":
            j = pat.find("]", i)
            out += pat[i:j + 1] if j > 0 else re.escape(c)
            i = (j + 1) if j > 0 else i + 1
        else:
            out += re.escape(c)
            i += 1
    return re.compile(out)


class Glob(Tool):
    name = "Glob"
    description = """Find files by name pattern: "**/*.py", "src/**/*.{ts,tsx}", "*.md" (a pattern without / matches
file names anywhere). Newest first. Follows .gitignore in a repository and skips hidden files unless hidden is true."""
    schema = schema({"pattern": {"type": "string"},
                     "path": {"type": "string", "description": "The folder to look in (default: the working folder)"},
                     "hidden": {"type": "boolean", "description": "Include hidden (dot) files"},
                     "limit": {"type": "integer", "description": "At most this many (default 200)"}}, ["pattern"])

    def summary(self, inp):
        return inp.get("pattern", "") + (f"  in {inp['path']}" if inp.get("path") else "")

    def run(self, ctx: Context, inp: dict) -> Result:
        root = ctx.path(inp.get("path") or ".")
        if not root.is_dir():
            raise ToolError(f"no folder {ctx.shown(root)}{_suggest(root, ctx)}")
        pat, limit = inp["pattern"].removeprefix("./"), max(1, int(inp.get("limit") or 200))
        hits = []
        for f in files_under(root, bool(inp.get("hidden")), _hide(ctx), pat):
            if _match(f.relative_to(root).as_posix(), f.name, pat):
                hits.append(f)
                if len(hits) >= 20000:
                    break
        if not hits:
            return Result(f"No files match {pat} in {ctx.shown(root)}")
        hits.sort(key=lambda f: -(f.stat().st_mtime if f.exists() else 0))
        out = "\n".join(ctx.shown(f) for f in hits[:limit])
        if len(hits) > limit:
            out += f"\n[showing {limit} of {len(hits)}; use a narrower pattern or path]"
        return Result(out, display={"count": len(hits)})


class Grep(Tool):
    name = "Grep"
    description = """Search file contents with a regular expression (Python/ripgrep syntax; literal: true for plain
text). output_mode: "files_with_matches" (default: the files, newest first), "content" (matching lines with line
numbers; context adds lines around) or "count". Narrow with glob ("*.py", "**/*.{ts,tsx}") or path. Follows .gitignore.
Use it instead of grep or rg in Bash."""
    schema = schema({"pattern": {"type": "string"},
                     "path": {"type": "string", "description": "A file or folder (default: the working folder)"},
                     "glob": {"type": "string", "description": "Only files matching this glob"},
                     "output_mode": {"type": "string", "enum": ["files_with_matches", "content", "count"]},
                     "literal": {"type": "boolean", "description": "The pattern is plain text, not a regex"},
                     "case_insensitive": {"type": "boolean"},
                     "multiline": {"type": "boolean", "description": "Let the pattern span lines (. matches newlines)"},
                     "context": {"type": "integer", "description": "Lines before and after each match (content mode)"},
                     "head_limit": {"type": "integer", "description": "At most this many output lines (default 250)"},
                     "offset": {"type": "integer", "description": "Skip this many output lines first"}}, ["pattern"])

    def summary(self, inp):
        return inp.get("pattern", "") + (f"  in {inp['path']}" if inp.get("path") else "") + \
            (f"  ({inp['glob']})" if inp.get("glob") else "")

    def run(self, ctx: Context, inp: dict) -> Result:
        root = ctx.path(inp.get("path") or ".")
        if not root.exists():
            raise ToolError(f"no file or folder {ctx.shown(root)}{_suggest(root, ctx)}")
        mode = inp.get("output_mode") or "files_with_matches"
        limit, skip = max(1, int(inp.get("head_limit") or 250)), max(0, int(inp.get("offset") or 0))
        pat = re.escape(inp["pattern"]) if inp.get("literal") else inp["pattern"]
        flags = (re.I if inp.get("case_insensitive") else 0) | (re.S | re.M if inp.get("multiline") else 0)
        try:
            rx = re.compile(pat, flags)
        except re.error as e:
            raise ToolError(f"invalid regex: {e}; set literal to search plain text")
        g, ctxn = inp.get("glob"), max(0, int(inp.get("context") or 0))
        files = [root] if root.is_file() else files_under(root, True, _hide(ctx))
        found = []                                   # (file, [(line_no, text, is_match)])
        for f in files:
            if g and not _match(f.relative_to(root).as_posix() if root.is_dir() else f.name, f.name, g):
                continue
            try:
                if f.stat().st_size > 10_000_000:
                    continue
                data = f.read_bytes()
            except OSError:
                continue
            if b"\0" in data[:4000]:
                continue
            text = data.decode("utf-8", "replace")
            if inp.get("multiline"):
                ms = list(rx.finditer(text))
                if not ms:
                    continue
                hit_lines = sorted({text.count("\n", 0, m.start()) for m in ms})
            else:
                lines_ = text.split("\n")
                hit_lines = [i for i, l in enumerate(lines_) if rx.search(l)]
                if not hit_lines:
                    continue
            found.append((f, text, hit_lines))
            if len(found) > 20000:
                break
        if not found:
            return Result(f"No matches for {inp['pattern']!r} in {ctx.shown(root)}")
        out = []
        if mode == "files_with_matches":
            found.sort(key=lambda x: -(x[0].stat().st_mtime))
            out = [ctx.shown(f) for f, _, _ in found]
        elif mode == "count":
            out = [f"{ctx.shown(f)}:{len(h)}" for f, _, h in found]
        else:
            for f, text, hits in found:
                lines_ = text.split("\n")
                show = sorted({j for i in hits for j in range(max(0, i - ctxn), min(len(lines_), i + ctxn + 1))})
                hs, prev = set(hits), None
                for j in show:
                    if prev is not None and j != prev + 1:
                        out.append("--")
                    l = lines_[j]
                    if len(l) > LONG_LINE:
                        m = rx.search(l)
                        a = max(0, (m.start() if m else 0) - 200)
                        l = ("…" if a else "") + l[a:a + 600] + " …[long line]"
                    out.append(f"{ctx.shown(f)}:{j + 1}{':' if j in hs else '-'}{l}")
                    prev = j
        total = len(out)
        out = out[skip:skip + limit]
        text = "\n".join(out)
        if skip + limit < total:
            text += f"\n[showing {skip + 1}-{skip + len(out)} of {total} lines; continue with offset {skip + limit}]"
        n = sum(len(h) for _, _, h in found)
        return Result(ctx.spill(text), display={"files": len(found), "matches": n})
