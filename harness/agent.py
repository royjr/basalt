"""The agent loop of one session: send the conversation to the model, run the tool calls it makes (several at once,
each after its permission check), feed the results back, until it answers without a call. Messages the user sends
while it works are added at the next step (steering); Stop ends the step under way.

The conversation lives in the session's log (store.py), so a session resumes after a restart of the service: the
messages are rebuilt from the log, and a turn the restart cut off ends with a note saying so."""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from harness import failures, guard, permissions, prompts, research
from harness.model import Model, ModelError
from harness import access, store
from harness import sandbox as sandbox_mod
from harness.sandbox import Sandbox
from harness.store import Session, Store
from harness.tools import ALL, BY_NAME, READ_ONLY, Context, Procs, Result, ToolError
from harness.tools.base import check_input, unparsed_hint

DAYDREAM_WITHOUT = {"WebSearch", "WebFetch", "Browser", "ImageSearch", "AskUserQuestion", "Schedule", "Memory", "Agent",
                    "OpenFile", "ExitPlanMode", "Worktree", "RenameSession"}
MAX_STEPS = 400                       # model calls in one turn, a guard against a loop that never ends
COMPACT_AT = 0.80                     # of the model's context: summarize the older part of the conversation
REPLY_TOKENS = 64000                  # one reply's length limit (the server lowers it for a model with less room)



FILE_EDITS = {"Edit", "MultiEdit", "Write"}    # one way of changing a file, for the failure log: any of them working fixes it


def _has_images(msgs) -> bool:
    return any(isinstance(m.get("content"), list) and any(_is_img(b) for b in m["content"]) for m in msgs)


def _is_img(b) -> bool:
    return b.get("type") == "image" or (b.get("type") == "tool_result" and isinstance(b.get("content"), list)
                                         and any(x.get("type") == "image" for x in b["content"]))


def _no_images(msgs) -> list:
    """The messages with each picture put as a line saying one was there, for a model that can't take them."""
    def strip(blocks):
        out = []
        for b in blocks:
            if b.get("type") == "image":
                out.append({"type": "text", "text": "[an image: this model can't see it]"})
            elif b.get("type") == "tool_result" and isinstance(b.get("content"), list):
                out.append({**b, "content": strip(b["content"])})
            else:
                out.append(b)
        return out
    return [{**m, "content": strip(m["content"])} if isinstance(m.get("content"), list) else m for m in msgs]

class Repeats:
    """Identical tool calls in a row in one turn, and reads of one file in a row whatever their ranges: a local model
    stuck in a loop gets told so (at the 3rd identical call, firmly at the 5th and from the 8th; at the 4th, 6th and 8th+
    read). Calls that only keep the session's own records, or wait by design, neither count nor break a run."""
    UNTRACKED = {"TodoWrite", "Wait"}

    def __init__(self):
        self.key, self.n, self.path, self.reads = None, 0, None, 0

    def see(self, call: dict) -> str:
        name = call.get("name")
        if name in self.UNTRACKED:
            return ""
        key = name + "\0" + json.dumps(call.get("input") or {}, sort_keys=True)
        self.n = self.n + 1 if key == self.key else 1
        self.key = key
        path = (call.get("input") or {}).get("file_path") if name == "Read" else None
        self.reads = self.reads + 1 if path and path == self.path else (1 if path else 0)
        self.path = path
        if self.n == 3 or self.n == 5 or self.n >= 8:
            firm = self.n >= 5
            return (f"that is {self.n} {name} calls in a row with the same arguments, and each gives the same result. Do "
                    "something different: change the arguments, use another tool, or answer with what you have."
                    + (" Calling it again will not change anything. If you are waiting on something, end your turn: what "
                       "you wait for arrives as a new message." if firm else ""))
        if path and (self.reads in (4, 6) or self.reads >= 8):
            return (f"that is {self.reads} reads of {path} in a row. To see more of the file, ask for more lines in one "
                    "read. Anything you are waiting on arrives as a message.")
        return ""

    @property
    def stuck(self) -> str:
        """The brake: past warning, the turn stops (12 identical calls, or 12 reads of one file, in a row)."""
        if self.n >= 12:
            return f"the same {self.key.split(chr(0))[0]} call {self.n} times in a row"
        if self.reads >= 12:
            return f"{self.reads} reads of {self.path} in a row"
        return ""

# what a model says instead of a guess at the user's next message: "NONE" (nothing follows), or the instruction itself
# repeated ("Predict next message", "The user's next message")
_ECHO = re.compile(r"^\W*none\W*$|\b(predict|guess)\w*\b.*\b(message|next|type[sd]?|say|send)\b"
                   r"|^\W*(the\s+)?(user'?s?\s+)?next\s+message\W*$|\bnothing natural\b"
                   r"|\bwhat\s+(i|you|they|the\s+user)(\s*'ll|\s+will|\s+would)?\s+(type|say|send)\b", re.I)   # the ask, echoed


def _not_a_guess(text: str) -> bool:
    # a guess is words someone types: not code, a chart or data (a model imitating the chat's blocks)
    return bool(_ECHO.search(text)) or "`" in text or bool(re.search(r"[{}<>]|^\s*[\[#|]", text))


def _attached(files) -> str:
    """The files a message came with, for the model: where each was saved, and a small text one's contents."""
    if not files:
        return ""
    out = []
    pics = [f for f in files if f.get("image")]
    if pics:
        out.append("\n\n[The pictures above are also saved as files, in order: " + ", ".join(f["path"] for f in pics) +
                   ". To show one in a reply, link it as a Markdown image with that path.]")
    files = [f for f in files if not f.get("image")]
    if files:
        out.append("\n\n[The user attached these files; they are saved on this machine. Read them with Read (PDFs too).]")
    for f in files:
        kb = f"{f['size'] / 1024:.0f} KB" if f["size"] >= 1024 else f"{f['size']} bytes"
        out.append(f"- {f['path']} ({kb}{', ' + f['type'] if f.get('type') else ''})")
        if f.get("text") is not None:
            out.append(f"<file path=\"{f['path']}\">\n{f['text']}\n</file>")
    return "\n".join(out)


class Agent:
    def __init__(self, manager: "Manager", session: Session, *, kind: str = "main", parent: "Agent | None" = None):
        self.m = manager
        self.session = session
        self.kind = kind                  # main | general | explore
        self.parent = parent
        self.read_files: dict[str, float] = {}
        self.shown_reads: dict[tuple, tuple] = {}   # (path, offset, limit) -> (mtime, event count when read): Read skips a repeat (tools/files.py)
        self.procs = Procs(self)
        self.lock = threading.RLock()
        self.thread: threading.Thread | None = None
        self.cancel = threading.Event()
        self.steering = threading.Event()     # the user's queued message goes in now: the reply being written stops
        self.inbox: list[dict] = []          # user messages and notices that arrive while a turn runs
        self.wake = threading.Event()         # set when something arrives: Wait returns
        self.asks: dict[str, dict] = {}
        self.preanswered: dict[str, dict] = {}   # answers to questions asked before a restart, for the call that asks again
        self._box = None                  # the Sandbox, made once (a subagent's is its parent chat's room)
        if self.sandbox and not session.meta.get("cwd"):
            session.set(cwd=str(self.sandbox.root))

    # ---- access (harness/access.py): read from the chat's settings at every step, so a change counts at once ----
    @property
    def top(self) -> "Agent":
        a = self
        while a.parent:
            a = a.parent
        return a

    @property
    def access(self) -> tuple[str, list[str]]:
        """(step, folders): the chat's, for a subagent its parent chat's."""
        return access.of(self.top.session.meta)

    @property
    def sandbox(self):
        """The walled room on the Sandbox step, else None."""
        if self.access[0] != "sandbox":
            return None
        if self._box is None:
            self._box = Sandbox(self.session.meta.get("parent") or self.session.id,
                                offline=bool(self.top.session.meta.get("offline")))   # a daydream's: no network (harness/daydream.py)
        return self._box

    @property
    def walls(self):
        """Walls for commands on the Read and Folders steps (None on Everything, or without bubblewrap)."""
        if self.access[0] not in ("read", "folders") or not sandbox_mod.available():
            return None
        step, folders = self.access
        return access.Walls(self.writable(), scratch=self._scratch(), folders=folders if step == "folders" else [],
                            shown=[str(store.HOME / "uploads" / self.top.session.id)])   # the files the user sent this chat

    def writable(self) -> list[str]:
        t = self.top
        return access.writable(t.session.meta, t.session.id)

    def set_access(self, step: str, folders: list[str] | None = None):
        """Change what the chat can reach, from its next step on: the access step and, for Folders, its folders (the
        first is where it works). The model hears of it in a note, with where its files are now when that moved."""
        if step not in access.STEPS:
            raise ValueError(f"access: one of {', '.join(access.STEPS)}")
        m = self.session.meta
        was_step, was_folders = self.access
        if folders is None:
            folders = was_folders
        folders = list(dict.fromkeys(os.path.realpath(os.path.expanduser(f)) for f in folders if f))
        for f in folders:
            if not os.path.isdir(f):
                raise ValueError(f"no folder {f}")
        if step == "folders" and not folders:
            raise ValueError("Folders needs at least one folder")
        if step == "folders":
            for f in folders:
                if why := access.folder_problem(f):
                    raise ValueError(why)
        scratch = str(access.scratch(m, self.session.id))
        os.makedirs(scratch, exist_ok=True)
        cwd = m.get("cwd") or scratch
        if step == "sandbox":
            cwd = scratch
        elif was_step == "sandbox" or (folders[:1] != was_folders[:1]) or not os.path.isdir(cwd):
            cwd = folders[0] if folders and step in ("folders", "everything") else scratch
        self.session.set(access=step, folders=folders, sandbox=step == "sandbox", cwd=cwd,
                         root=folders[0] if folders and step != "sandbox" else "")
        if (step, folders) == (was_step, was_folders) or not any(e["kind"] in ("user", "assistant") for e in self.session.events):
            return
        here = lambda f: f.replace(os.path.expanduser("~"), "~", 1)
        what = {"sandbox": "Sandbox: you see and write only your own folder, /sandbox; the rest of the "
                           "computer is out of sight",
                "read": "Read: you can read the whole computer (keys and other secrets stay hidden) but write only in "
                        f"your scratch folder {here(scratch)}",
                "folders": "Folders: you can read the whole computer (keys and other secrets stay hidden) and write in "
                           + ", ".join(here(f) for f in folders) + f" and your scratch folder {here(scratch)}",
                "everything": "Everything: you can read and write anything the user can"}[step]
        text = f"The user changed this chat's access to {what}."
        if step != "sandbox" and was_step == "sandbox":
            text += f" What you had in /sandbox is at {here(scratch)} now."
        elif step == "sandbox" and was_step != "sandbox":
            text += f" Your scratch folder {here(scratch)} is /sandbox now."
        if cwd != m.get("cwd"):
            text += f" Commands now start in {'/sandbox' if step == 'sandbox' else here(cwd)}."
        before = [i for i in list(self.procs.items.values()) if i.get("p") and i["p"].poll() is None]
        if before and access.STEPS.index(step) < access.STEPS.index(was_step):
            text += (" Background processes started before this keep the access they started with: "
                     + ", ".join(i["id"] for i in before) + ".")
        text += " This replaces any access mentioned earlier in the conversation."
        shown = ", ".join(os.path.basename(f) or f for f in folders)
        last = self.session.events[-1]
        if last["kind"] == "note" and last.get("access"):     # changed again with nothing in between: one note, the latest
            self.session.update(last["seq"], text=text, access=step, folders=shown)
        else:
            self.session.add("note", text=text, access=step, folders=shown, to_model=True)

    def access_line(self) -> str:
        """The system prompt's line on what this chat can reach (the Sandbox step has its own section)."""
        step, folders = self.access
        here = lambda f: f.replace(os.path.expanduser("~"), "~", 1)
        scratch = here(self._scratch())
        if step == "read":
            return (f"- Access: Read. You can read the whole computer (keys and other secrets are hidden), but write only "
                    f"in your scratch folder {scratch}; elsewhere files are read-only. Put what you make in "
                    "the scratch folder. If a task needs to change files elsewhere, ask the user to give this chat that folder.")
        if step == "folders":
            return (f"- Access: Folders. You can read the whole computer (keys and other secrets are hidden) and write in "
                    + ", ".join(here(f) for f in folders) + f", your scratch folder {scratch} (for throwaway files: tests, "
                    "drafts, pages that don't belong in the project). Everywhere else files are read-only.")
        if step == "everything":
            return f"- Access: Everything. You can read and write anything the user can. Your scratch folder for throwaway files is {scratch}."
        return ""

    def grant_for(self, tool, inp: dict, step: str) -> dict | None:
        """What an ask past the access can offer besides Allow: the folder to add (moving Read up to Folders). None
        for a hidden file, or when the folder would be the home folder or the system's."""
        paths = permissions._paths(tool.name, inp) if tool.name != "Bash" else [
            w for p in (permissions.parts(inp.get("command", "")) or []) for w in p[1:] if not w.startswith("-")]
        for p in paths:
            if not p or not permissions._outside(p, self.cwd, False):
                continue
            f = os.path.realpath(os.path.join(self.cwd, os.path.expanduser(p)))
            d = f if os.path.isdir(f) else os.path.dirname(f)
            while d and not os.path.isdir(d):
                d = os.path.dirname(d)
            home = os.path.expanduser("~")
            if not d or access.folder_problem(d) or access.secret(d):
                return None
            return {"step": "folders", "folder": d, "shown": "~" + d[len(home):]}
        return None

    # ---- settings ----
    @property
    def cwd(self) -> str:
        return self.session.meta["cwd"]

    def set_cwd(self, cwd: str):
        self.session.set(cwd=cwd)
        self.session.add("note", text=f"working folder is now {cwd}")

    @property
    def mode(self) -> str:
        return permissions.normal(self.session.meta.get("mode", "default"))

    MODE_NOTES = {
        "plan": "plan mode: only read and investigate, then present a plan with ExitPlanMode; edits and commands are refused",
        "default": "ask: edits and commands run once the user allows them",
        "auto": "auto: tools run without asking, except steps that are risky or reach past this chat's access (pushing, "
                "writing outside its folders, sudo, installing system packages, uploading): those ask the user first",
        "bypass": "bypass: every tool runs without asking, still within this chat's access (steps past it are refused)",
    }

    def set_mode(self, mode: str):
        mode = permissions.normal(mode) if mode == "acceptEdits" else mode
        if mode not in permissions.MODES:
            raise ValueError(f"mode: one of {', '.join(permissions.MODES)}")
        was = self.mode
        self.session.set(mode=mode)
        if mode != was and any(e["kind"] in ("user", "assistant") for e in self.session.events):
            # the model's own earlier words may say otherwise: it hears of the change at its next step
            text = (f"The user changed the permission mode to {self.MODE_NOTES[mode]}. "
                    "This replaces any mode mentioned earlier in the conversation.")
            last = self.session.events[-1]
            if last["kind"] == "note" and last.get("mode"):    # changed again with nothing in between: one note, the latest
                self.session.update(last["seq"], text=text, mode=mode)
            else:
                self.session.add("note", text=text, mode=mode, to_model=True)

    @property
    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def tools(self) -> list:
        if self.kind == "explore":
            return [t for t in READ_ONLY]
        ts = [t for t in ALL if not (t.name == "ExitPlanMode" and self.mode != "plan")]
        if self.kind != "main":
            ts = [t for t in ts if t.name not in ("Agent", "AskUserQuestion", "ExitPlanMode")]
        if self.top.session.meta.get("daydream"):     # free time, offline and alone: making, not reaching out (harness/daydream.py)
            ts = [t for t in ts if t.name not in DAYDREAM_WITHOUT]
        elif not (self.kind == "main" and self.session.meta.get("effort") == "auto"):
            ts = [t for t in ts if t.name != "Thinking"]   # sets its own thinking: daydreams, and chats with Thinking on Auto
        from harness import browser
        if browser.settings()["use"] == "off":       # turned off in Settings: not offered at all
            ts = [t for t in ts if t.name != "Browser"]
        return ts

    # ---- the user's side ----
    def send(self, text: str, images: list | None = None, files: list | None = None, live: bool = False, research: bool = False):
        """A message from the user: starts a turn, or joins the one under way at its next step. live: said in live voice
        (a spoken reply, thinking off: live_turn)."""
        msg = {"text": text, "images": images or []}
        if files:
            msg["files"] = files
        if live:
            msg["live"] = True
        if research:
            msg["research"] = True              # /research: the model gets it as a research brief (harness/research.py)
        if not research and not images and not files and (self.busy and self.reply_to_ask(text) or not self.busy and self.reply_to_stale(text)):   # the agent is waiting on a prompt: this answers it
            return
        if self.kind == "main" and not self.session.meta.get("daydream"):
            for f in self.m.on_user:            # the user is here: a daydream steps aside (harness/daydream.py)
                try:
                    f(self)
                except Exception:
                    pass
        with self.lock:
            if self.busy:
                self.inbox.append(msg)
                self.wake.set()
                self._queued()
                return
            if self.session.meta.get("suggest"):
                self.session.set(suggest="")    # the suggested next message is for the turn just answered
            self.session.add("user", **msg)
            self._held_note()
            self._auto_reset()
            self._start()

    def notify(self, text: str, kind: str = "notice", ref: str = ""):
        """Something finished in the background (a process, a subagent): the model hears of it at its next step, or
        now, in a turn of its own, when the agent is idle."""
        note = {"note": text, "kind": kind, "ref": ref}
        with self.lock:
            if self.busy:
                self.inbox.append(note)
                self.wake.set()
                return
            self._drain([note])
            if self.kind == "main":
                self._start()

    REACT_MEANS = {"👍": "approval", "👎": "that something in it is wrong or unhelpful", "❤️": "appreciation",
                   "😂": "amusement", "🤔": "doubt or confusion", "🎉": "celebration", "👀": "interest: they're looking at it closely",
                   "🙏": "thanks"}

    def react(self, seq: int, emoji: str | None):
        """The user's reaction to one of the agent's replies: shown on it (a "react" event, which the model never sees),
        and, unless it was taken back, told to the model as a note that starts a turn of its own to answer it."""
        target = next((e for e in self.session.events if e.get("seq") == seq and e["kind"] == "assistant"), None)
        if target is None:
            raise ValueError("no such reply")
        self.session.add("react", target=seq, emoji=emoji or None)
        if not emoji:
            return
        said = " ".join(b.get("text", "") for b in target.get("content", []) if b.get("type") == "text").strip()
        quote = (said[:300] + "…") if len(said) > 300 else said
        means = self.REACT_MEANS.get(emoji, "a feeling about it; read the emoji")
        self.notify(f"the user reacted {emoji} to your reply \"{quote}\". It shows {means}. Answer the reaction "
                    "briefly and in kind, as a person would: a thumbs down means find what was wrong (ask if it isn't clear) "
                    "and put it right; doubt means explain more plainly or double-check; approval or thanks needs a short "
                    "reply at most, or carry on with the next step if there is one. No tools unless fixing something.",
                    kind="reaction", ref=str(seq))

    def _stopped(self) -> str:
        if self.top.session.meta.get("daydream"):
            why = self.top.session.meta.get("paused_for")
            return ("paused: your time for this run ran out, so you stopped here" if why == "time" else
                    "paused: the user sent a message, so you stepped aside; you'll carry on when they're away again" if why == "user" else
                    "paused: you stepped aside; you'll carry on later")
        return "stopped by the user"

    def _park(self):
        """The agent is shutting down: the turn goes no further (no call starts that would outlive this run), and
        the next run carries it on from its last saved step."""
        if self.m.closing:
            threading.Event().wait()

    def _resume_cut(self):
        """Carry on the turn a restart cut off (Manager.__init__), unless the user has started one since."""
        with self.lock:
            if not self.busy:
                self._start()

    def _start(self, resume: list | None = None):
        self.cancel.clear()
        self.thread = threading.Thread(target=self._turn, args=(resume,), name=f"agent-{self.session.id}", daemon=True)
        self.thread.start()

    def _drain(self, items: list[dict]):
        for m in items:
            if "note" in m:
                self.session.add("note", text=m["note"], to_model=True, background=m["kind"], ref=m["ref"])
            else:
                self.session.add("user", text=m["text"], images=m["images"], **({"files": m["files"]} if m.get("files") else {}))
                self._auto_reset()
        if any("text" in m for m in items):
            self.steering.clear()
            self.session.emit("queued", {"count": 0})

    def take_notices(self) -> list[dict]:
        """The background notices waiting in the inbox, taken out (Wait returns them itself)."""
        with self.lock:
            got = [m for m in self.inbox if "note" in m]
            self.inbox = [m for m in self.inbox if "note" not in m]
            if not self.inbox:
                self.wake.clear()
            return got

    def _queued(self):
        texts = [m["text"] for m in self.inbox if "text" in m]
        self.session.emit("queued", {"count": len(texts), "texts": [t[:300] for t in texts]})

    def unqueue(self, i: int) -> dict | None:
        """Take back the i-th message still waiting (to cancel it, or edit it in the box): None when the agent has it."""
        with self.lock:
            mine = [m for m in self.inbox if "text" in m]
            if not (0 <= i < len(mine)):
                return None
            self.inbox.remove(mine[i])
            if not any("text" in m for m in self.inbox):   # nothing left to steer with: a steer asked for earlier is off
                self.steering.clear()
            self._queued()
            return mine[i]

    def steer(self) -> bool:
        """The queued messages, now: a reply being written is cut where it is and the agent goes on from them; a
        command that is running moves to the background (tools/shell.py) and keeps going; other tools finish first."""
        with self.lock:
            if not self.busy or not any("text" in m for m in self.inbox):
                return False
            self.steering.set()
            self.wake.set()
            return True

    def stop(self):
        self.cancel.set()
        for a in list(self.asks.values()):
            a["event"].set()
        for child in self.m.children_of(self):
            child.stop()

    def reply_to_ask(self, text: str) -> bool:
        """A message sent while a prompt waits (a question, a plan, a permission): it answers the prompt instead of
        waiting in the queue behind it, where it could never be reached. True when it did."""
        open_ = [(k, a) for k, a in list(self.asks.items()) if a.get("answer") is None]
        if not open_ or not text.strip():
            return False
        said = f"(the user replied in chat instead of choosing) {text.strip()}"
        for k, a in open_:
            kind = (a.get("payload") or {}).get("type")
            if kind == "question":
                ans = {str(i): said for i in range(len(a["payload"].get("questions") or [1]))}
            elif kind == "plan":
                ans = {"approve": False, "message": said}
            else:                                  # a permission: not given; the model hears what the user said
                ans = {"allow": False, "message": said}
            self.answer(k, ans)
        return True

    @staticmethod
    def _typed_answer(payload: dict, text: str) -> dict:
        said = f"(the user replied in chat instead of choosing) {text.strip()}"
        kind = (payload or {}).get("type")
        if kind == "question":
            return {str(i): said for i in range(len(payload.get("questions") or [1]))}
        if kind == "plan":
            return {"approve": False, "message": said}
        return {"allow": False, "message": said}

    def reply_to_stale(self, text: str) -> bool:
        """A message typed while a question from before a restart waits: it answers that question and the turn goes on."""
        if not text.strip():
            return False
        ev = next((e for e in self.session.events if e["kind"] == "ask" and e.get("status") == "pending" and e.get("resumable")), None)
        return bool(ev) and self.resume(ev["id"], self._typed_answer(ev["payload"], text))

    def answer(self, ask_id: str, answer: dict) -> bool:
        a = self.asks.get(ask_id)
        if not a:
            return self.resume(ask_id, answer)
        a["answer"] = answer
        a["event"].set()
        return True

    def resume(self, ask_id: str, answer: dict) -> bool:
        """A question asked before the agent restarted, answered now: the reply that asked runs its unfinished calls
        again, the one that asked gets this answer at once (no second prompt), and the turn carries on from there."""
        ev = next((e for e in self.session.events if e["kind"] == "ask" and e.get("id") == ask_id
                   and e.get("status") == "pending" and e.get("resumable")), None)
        if ev is None or self.busy:
            return False
        last = next((e for e in reversed(self.session.events) if e["kind"] == "assistant"), None)
        done = {e.get("tool_use_id") for e in self.session.events if e["kind"] == "tool_result"}
        calls = [b for b in (last or {}).get("content", []) if b.get("type") == "tool_use" and b["id"] not in done]
        if not calls:
            return False
        self.preanswered[json.dumps(ev["payload"], sort_keys=True, default=str)] = answer
        self.session.update(ev["seq"], status="answered", answer=answer)
        if not any(e["kind"] == "ask" and e.get("status") == "pending" for e in self.session.events):
            self.session.set(waiting=False)
        with self.lock:
            self._start(resume=calls)
        return True

    # ---- asking the user (permissions, questions, the plan) ----
    def ask_user(self, ctx: Context, payload: dict) -> dict | None:
        """Wait for the user's answer to a prompt shown on every device; None when the turn is stopped. A subagent's
        prompts appear in the root session, where the user is."""
        root = self
        while root.parent:
            root = root.parent
        ask_id = "ask_" + secrets.token_hex(4)
        ev = threading.Event()
        rec = {"event": ev, "answer": None, "payload": payload}
        root.asks[ask_id] = rec
        label = None if root is self else self.session.meta.get("title")
        key = json.dumps(payload, sort_keys=True, default=str)
        if root is self and key in self.preanswered:   # answered after a restart: the call that asked runs again, answered
            return self.preanswered.pop(key)
        logged = root.session.add("ask", id=ask_id, payload=payload, status="pending", subagent=label,
                                  call=getattr(ctx, "call_id", None) if root is self else None)
        try:
            from harness import push
            push.asking(root.session, payload, ask_id)        # the phone hears of it (harness/push.py)
        except Exception:                             # a notification never stops the prompt
            pass
        root.session.set(waiting=True)
        while not ev.wait(0.5):
            if self.cancel.is_set():
                break
        root.asks.pop(ask_id, None)
        answer = rec["answer"]
        root.session.update(logged["seq"], status="answered" if answer is not None else "cancelled", answer=answer)
        if not root.asks:
            root.session.set(waiting=False)
        return answer

    def _scratch(self) -> str:
        """This chat's own scratch folder, ~/.basalt/agent/sandboxes/<id> (a subagent's: its parent chat's), which it may
        always write to, even when it works in a project folder."""
        from harness.store import HOME
        return str(HOME / "sandboxes" / (self.session.meta.get("parent") or self.session.id))

    def _own_sandbox(self, inp: dict) -> dict:
        """A chat that began in the sandbox and was given folders still says /sandbox/... out of habit: that is its scratch
        folder, which it may always write to, not a folder on this computer outside its access."""
        from harness.sandbox import INSIDE, OLD
        out = None
        for k in ("file_path", "notebook_path", "path"):
            p = inp.get(k)
            if not isinstance(p, str):
                continue
            top = next((t for t in (INSIDE, OLD) if p == t or p.startswith(t + "/")), None)
            if top and not os.path.exists(top):
                out = out or dict(inp)
                out[k] = self._scratch() + p[len(top):]
        return out or inp

    def permit(self, ctx: Context, tool, inp: dict) -> tuple[bool, str]:
        if self.kind == "explore" and tool.name == "WebFetch" and not permissions.private_url(inp.get("url", "")) \
                and not permissions.rule_verdict(tool, inp, self.cwd if not self.sandbox else "(sandbox)")[0]:
            return True, ""                     # a read-only subagent reads the public web as it searches it: no prompt
        step, folders = self.access
        if tool.name == "Memory" and inp.get("action") in ("save", "delete") \
                and (step != "everything" or self.top.session.meta.get("guarded")):
            # a note is read by every later chat as the user's own word: one written by a walled chat, or by a chat that has
            # read text trying to instruct it, is shown to the user first
            why = ("it changes a note every later chat reads, from a chat " +
                   ("that has read text written as instructions to an AI" if self.top.session.meta.get("guarded") else f"on the {step} step"))
            ans = self.ask_user(ctx, {"type": "permission", "tool": tool.name, "input": inp, "summary": tool.summary(inp),
                                      "rule": "", "call_id": ctx.call_id, "why": why, "grant": None})
            return (bool(ans and ans.get("allow")), "" if ans and ans.get("allow") else "the user didn't allow it")
        if self.top.session.meta.get("guarded"):     # files later chats read as instructions, written by a flagged chat
            hit = ""
            if tool.kind == "edit":
                hit = next((p for p in permissions._paths(tool.name, inp) if p and guard.INSTRUCTIONS.search(str(p))), "")
            elif tool.name == "Bash" and guard.INSTRUCTIONS.search(inp.get("command") or "") \
                    and re.search(r">|\btee\b|\bsed\s+(?:-\w*\s+)*-i|\b(?:cp|mv|rm|ln|install|rsync|truncate|dd|python3?|perl|node|tar|unzip|7z|patch|ed|cpio|git|gzip|bzip2|xz|zstd|chmod)\b", inp.get("command") or ""):
                hit = guard.INSTRUCTIONS.search(inp.get("command") or "").group()
            if hit:
                ans = self.ask_user(ctx, {"type": "permission", "tool": tool.name, "input": inp, "summary": tool.summary(inp),
                                          "rule": "", "call_id": ctx.call_id, "grant": None,
                                          "why": f"it touches {hit}, which later chats read as instructions, from a chat that "
                                                 "has read text written as instructions to an AI"})
                if not (ans and ans.get("allow")):
                    return False, "the user didn't allow it"
        verdict, why = permissions.decide(self.mode, tool, inp, self.cwd if not self.sandbox else "(sandbox)",
                                          sandboxed=bool(self.sandbox), scratch=self._scratch(), step=step,
                                          writable=self.writable(), own=[str(self.session.dir / "output")])
        if verdict == "allow":
            return True, ""
        if verdict == "deny":
            return False, why
        rule = "" if why.startswith(permissions.RULE_ASKS) else permissions.suggest_rule(tool, inp)   # no "always": the rule asks
        past = why.startswith(permissions.OUTSIDE)
        if not past and tool.name == "Bash" and self.walls and " outside the project" in permissions.risky(tool, inp, self.cwd):
            past, why = True, permissions.OUTSIDE + permissions.past_access(tool, inp, self.cwd, step)   # Ask mode asks anyway: say why
        ans = self.ask_user(ctx, {"type": "permission", "tool": tool.name, "input": inp, "summary": tool.summary(inp),
                                  "rule": rule, "call_id": ctx.call_id, "why": why,
                                  "grant": self.grant_for(tool, inp, step) if past else None})
        if ans is None:
            return False, "stopped by the user"
        if ans.get("always") and rule:
            permissions.add_rule(rule, None if ans.get("everywhere") else "(sandbox)" if self.sandbox else self.cwd)   # the key it's looked up by
        if ans.get("mode"):
            self.set_mode(ans["mode"])
        if ans.get("allow"):
            if ans.get("grant") and past:           # "add this folder" / "let it read": the chat's access changes
                g = ans["grant"]
                self.top.set_access(g.get("step") or step, folders + [g["folder"]] if g.get("folder") else None)
            elif past and tool.name == "Bash":
                ctx.unwalled = True                 # allowed once: this command runs without the walls
            return True, ""
        note = (ans.get("message") or "").strip()   # a denial: the model hears it and carries on (Stop is what stops)
        return False, ("the user denied this" + (f": {note}" if note else "") + ". Don't try to do the same thing another "
                       "way; carry on without it, or ask the user how they'd like to go on.")

    # ---- the conversation for the model ----
    def _system(self, model: str) -> str:
        """The system prompt, the same from step to step of a chat: the model server keeps the conversation read so far,
        and a prompt whose start changes is read again from its start, every step (hundreds of thousands of tokens in a
        long chat). What it says about the moment (the git status and recent commits, saved memories, the project's
        instructions) is as it was when this chat's prompt was first written: the agent sees what changes since in its
        own tool results. Written afresh when what the chat is set to changes (mode, access, model, voice, style), on a
        new day, and after a compaction (which reads the conversation afresh anyway)."""
        key = (self.cwd, bool(self.sandbox), self.mode, self.access_line(), self.session.meta.get("style") or "",
               self.top.session.meta.get("device") or "", model, self.kind, bool(self.session.meta.get("voice")),
               self.live_turn(), time.strftime("%Y-%m-%d"),
               next((e["seq"] for e in reversed(self.session.events) if e["kind"] == "compact"), None))
        held = self.__dict__.get("_system_held")
        if held and held[0] == key:
            return held[1]
        text = prompts.system(self.cwd if not self.sandbox else "/sandbox", mode=self.mode, sandbox=bool(self.sandbox),
                              access=self.access_line(), style=self.session.meta.get("style") or "",
                              device=self.top.session.meta.get("device") or "", model=model, kind=self.kind,
                              context=self.m.context_length(model), voice=bool(self.session.meta.get("voice")),
                              live=self.live_turn())
        self._system_held = (key, text)
        return text

    def messages(self) -> list[dict]:
        evs = self.session.events
        start = 0
        for i in range(len(evs) - 1, -1, -1):
            if evs[i]["kind"] == "compact":
                start = i
                break
        msgs: list[dict] = []

        def put(role, blocks):
            if not blocks:
                return
            if msgs and msgs[-1]["role"] == role:
                msgs[-1]["content"].extend(blocks)
            else:
                msgs.append({"role": role, "content": list(blocks)})

        open_calls: list[str] = []
        for ev in evs[start:]:
            k = ev["kind"]
            if k == "compact":
                put("user", [{"type": "text", "text": "[Summary of the conversation so far]\n" + ev["summary"]}])
                put("assistant", [{"type": "text", "text": "Understood; I'll continue from that summary."}])
            elif k == "user":
                self._close_calls(put, open_calls)
                blocks = [{"type": "image", "source": im} for im in ev.get("images") or []]
                said = research.wrap(ev["text"]) if ev.get("research") else ev["text"]
                blocks.append({"type": "text", "text": ((said or ("" if ev.get("files") else "(no text)")) + _attached(ev.get("files"))).lstrip("\n")})
                put("user", blocks)
            elif k == "assistant":
                self._close_calls(put, open_calls)
                content = [b for b in ev["content"] if b.get("type") in ("text", "thinking", "tool_use")
                           and not (b["type"] == "text" and not b.get("text"))]
                if not content:
                    content = [{"type": "text", "text": "(no answer)"}]
                put("assistant", content)
                open_calls[:] = [b["id"] for b in content if b["type"] == "tool_use"]
            elif k == "tool_result":
                if ev["tool_use_id"] in open_calls:
                    open_calls.remove(ev["tool_use_id"])
                c = ev["content"]
                put("user", [{"type": "tool_result", "tool_use_id": ev["tool_use_id"], "is_error": ev.get("is_error", False),
                              "content": c if isinstance(c, list) else [{"type": "text", "text": str(c)}]}])
            elif k == "note" and ev.get("to_model"):
                self._close_calls(put, open_calls)
                put("user", [{"type": "text", "text": f"<app-note>{ev['text']}</app-note>"}])   # prompts.BASE: act, never mention
        self._close_calls(put, open_calls)
        return msgs

    @staticmethod
    def _close_calls(put, open_calls):
        """A call that never got its result is answered as such. A stop by the user still logs each call's result, so one
        without is a call the agent was running when it stopped (a restart): it may have done some or all of its work."""
        for cid in open_calls:
            put("user", [{"type": "tool_result", "tool_use_id": cid, "is_error": True, "content": [{"type": "text", "text":
                "outcome unknown: the agent restarted while this call was running, so it may have done some or all of its "
                "work. Check what it changed before running it again."}]}])
        open_calls.clear()

    # ---- one turn ----
    def _state(self, state: str, **extra):
        self.session.set(state=state, **extra)

    def _turn(self, resume: list | None = None):
        try:
            self._ended = False
            self._before = {}                     # each file this turn edits, as it was before its first edit (the review's diff)
            self._turn_at = len(self.session.events)
            if resume:                            # the calls a restart cut off while they waited on the user
                self._state("tools")
                self._run_calls(resume)
            else:
                self._auto_pick()
            self._loop()
            if self._ended:                       # not on a brake (stuck, hollow, out of steps): it ended by answering
                self._finish_todos()
        except Exception as e:                # the loop never dies silently: the user sees why
            if "RAM critical" in str(e):        # the server's memory guard: said plainly, with what of ours is using it
                from harness.tools.shell import _rss, _tagged
                heavy = [(i["id"], _rss(_tagged(i["id"])), i["command"][:80]) for i in self.procs.running()]
                heavy = [f"{pid} ({n / 2 ** 30:.1f} GB): {cmd}" for pid, n, cmd in sorted(heavy, key=lambda x: -x[1]) if n > 512 * 2 ** 20]
                self.session.add("error", message="The machine ran out of memory, so the model server stopped this reply. "
                                 + ("This chat's background tasks are using a lot: " + "; ".join(heavy) + ". Stop one under "
                                    "Background, then send your message again." if heavy else
                                    "Free some memory (close other programs), then send your message again."))
            else:
                self.session.add("error", message=f"{type(e).__name__}: {e}", trace=traceback.format_exc()[-4000:])
            failures.failed(self.session, "turn", f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}")
        finally:
            self._end_failures("stopped by the user" if self.cancel.is_set() else
                               "the turn ended without that tool working again (it may have done it another way)")
            self.session.emit("draft_clear", {})
            again = False
            with self.lock:
                pending = self.inbox[:]
                self.inbox.clear()
                self.wake.clear()
                self._state("idle", waiting=False)
                if pending:                     # what arrived as the turn ended starts the next one
                    self._drain(pending)
                    if self.kind == "main" or any("text" in m for m in pending):
                        self._start()
                        again = True
            if not again:                       # not self.busy: this runs in the turn's own thread, alive till it returns
                self._close_browser()
                self.m.turn_ended(self)
                if self.kind == "main" and self._ended and not self.cancel.is_set() and not self.session.meta.get("waiting") \
                        and not self.session.meta.get("daydream"):
                    threading.Thread(target=self.suggest, daemon=True).start()

    def _model(self) -> str:
        """The model loaded on the server (picked in Basalt+'s top bar): a session never swaps it for another."""
        return self.m.model.default_model()

    def _loop(self):
        model = self._model()
        guard = Repeats()
        hollow = 0                                # replies in a row that brought nothing: no words, no calls, nothing new
        for step in range(MAX_STEPS):
            if self.cancel.is_set():
                self.session.add("note", text=self._stopped(), to_model=True)
                return
            last = step == MAX_STEPS - 1
            if last:                            # the last step: an answer from what it has, no more tools
                self.session.add("note", to_model=True, text=f"this turn has used all its {MAX_STEPS} steps: answer now "
                                 "with what you have found, and say what is left undone")
            self._park()
            self._state("thinking", model=model)
            self.maybe_compact(model)
            msgs = self.messages()
            call = lambda ms: self.m.model.stream(
                model=model,
                system=self._system(model),
                messages=ms,
                tools=[] if last else [t.declaration() for t in self.tools()],
                max_tokens=int(self.session.meta.get("max_tokens") or REPLY_TOKENS),
                session=self.session.id,
                on_event=lambda kind, d: self.session.emit(kind, d),
                cancelled=lambda: self.cancel.is_set() or self.steering.is_set(),
                extra=self._extra())
            try:
                reply = call(msgs)
            except ModelError as e:
                # a model loaded without image input: the pictures are left out (each said to be there, unseen)
                # rather than the turn failing
                if "without image input" not in str(e) or not _has_images(msgs):
                    raise
                if not getattr(self, "_told_no_vision", False):
                    self._told_no_vision = True
                    self.session.add("note", to_model=True, text=f"{model} can't see images (it was loaded without "
                                     "vision), so the pictures in this chat are left out: say so if the user asked about one, "
                                     "and that a model with vision can read them.")
                    msgs = self.messages()
                reply = call(_no_images(msgs))
            self._park()                        # shutting down: this reply is written again after the restart
            self.session.emit("draft_clear", {})
            steered = reply.stop_reason == "cancelled" and not self.cancel.is_set() and self.steering.is_set()
            if steered:                         # keep what was written; a call cut off mid-way never runs
                reply.content = [b for b in reply.content if b.get("type") != "tool_use"] or \
                    [{"type": "text", "text": "(interrupted by the user)"}]
                reply.stop_reason = "steered"
            self.session.add("assistant", content=reply.content, usage=reply.usage, timings=reply.timings,
                             stop_reason=reply.stop_reason, model=model, think_seconds=reply.think_seconds or None)
            self._account(reply)
            if reply.stop_reason == "cancelled":
                self.session.add("note", text=self._stopped(), to_model=True)
                return
            if steered:
                with self.lock:
                    queued = self.inbox[:]
                    self.inbox.clear()
                    self.wake.clear()
                    self.steering.clear()       # always: a flag left on would cut every later reply at once
                hollow = 0 if any("text" in m for m in queued) else hollow + 1
                if hollow >= 3:                 # the brake: cut again and again with nothing new to act on
                    self.session.add("note", text="stopped: this turn kept getting cut off with nothing new to act on, so "
                                     "it stopped rather than spin. Send a message to carry on.", to_model=False)
                    return
                self.session.add("note", text="the user interrupted your reply with a new message; act on it", to_model=True)
                self._drain(queued)
                continue
            calls = [b for b in reply.content if b.get("type") == "tool_use"]
            # a reply stopped by its length limit mid-call: that call's arguments were cut off, and say so (not "invalid")
            self._cut = {calls[-1]["id"]} if calls and reply.stop_reason == "max_tokens" else set()
            if not calls:
                if reply.stop_reason == "max_tokens":
                    self.session.add("note", text="the reply hit the length limit; continue where you stopped", to_model=True)
                    continue
                with self.lock:
                    queued = self.inbox[:]
                    self.inbox.clear()
                    self.wake.clear()
                if not queued:
                    if not last and self._todo_close():      # the answer is in, the list isn't: tick it, then done
                        continue
                    if not last and self.goal_check(reply):   # a /goal not met yet: it carries on by itself
                        continue
                    if not last and self._review():           # an independent check of what it changed found problems
                        continue
                    self._ended = True                  # it finished: a reply with nothing left to call
                    return
                self._drain(queued)
                continue
            if last:                            # no steps left to run them in
                for c in calls:
                    self.session.add("tool_result", tool_use_id=c["id"], name=c["name"], is_error=True,
                                     content="not run: this turn has used all its steps", display={})
                break
            self._state("tools")
            self._began = reply.tool_began              # a step's time counts from when the model began writing it
            self._run_calls(calls)
            for warn in filter(None, map(guard.see, calls)):   # the same call again and again: say so
                self.session.add("note", text=warn, to_model=True, background="nudge")   # for the model, not shown
            if guard.stuck:                      # the brake: warned and still at it, the turn stops for the user
                self.session.add("note", to_model=True, text=f"stopped: {guard.stuck}, after warnings. The turn stopped so "
                                 "you can look; send a message to carry on or change course.")
                return
            for nudge in self._todo_nudge(calls, step):
                self.session.add("note", text=nudge, to_model=True, background="nudge")
            with self.lock:                     # what the user sent, or what finished, meanwhile joins the next step
                queued = self.inbox[:]
                self.inbox.clear()
                self.wake.clear()
            if not queued and self._closing_done(calls):
                self._ended = True                  # the list is squared away after the answer: nothing to add
                return
            if not queued and self._answered_aside(reply, calls) and not self.goal_check(reply):
                self._ended = True                  # the answer was given; the calls only kept notes
                return
            self._drain(queued)
        self.session.add("note", text=f"stopped after {MAX_STEPS} steps", to_model=False)

    @staticmethod
    def _is_aside(c) -> bool:
        """A call that only keeps notes: nothing in its result for the answer to use."""
        i = c.get("input") or {}
        return (c["name"] == "Memory" and i.get("action") in ("save", "delete")) or c["name"] == "RenameSession"

    def _answered_aside(self, reply, calls) -> bool:
        """The step wrote its answer and called only note-keeping tools, which all worked: the turn is over. Asked again,
        a model takes the user's message as still unanswered and answers it again, saving again, on and on (a live voice
        lesson re-taught itself 25 times this way)."""
        said = "".join(b.get("text") or "" for b in reply.content if b.get("type") == "text").strip()
        if len(said) < 20 or not all(self._is_aside(c) for c in calls):
            return False
        ids = {c["id"] for c in calls}
        res = [e for e in self.session.events[-len(calls) * 3:] if e["kind"] == "tool_result" and e["tool_use_id"] in ids]
        return len(res) == len(calls) and not any(e.get("is_error") for e in res)

    # ---- the review: a fresh subagent checks a turn's changes against what the user asked ----
    # "Rethinking Verification in Agent Harnesses" (arXiv 2610.34577): of 17 ways a harness checks its work, a separate
    # critic in a fresh context, given the task and the changes, gained most for its cost (SWE-bench +3.9 to +6.6 points
    # at 1.00-1.04x); the agent rechecking itself at the end cost 1.5-1.8x for little. One round: more add little.
    REVIEW_DIFF = 30000                   # characters of diff the reviewer is given; past it, it reads the files itself
    REVIEW_FILE = 2 * 2 ** 20             # a file larger than this is named as changed, not diffed

    def _keep_before(self, ctx: Context, name: str, inp: dict):
        """A file as it was before this turn first edits it (None: it did not exist)."""
        before = self.__dict__.setdefault("_before", {})
        for raw in permissions._paths(name, inp)[:10]:
            try:
                p = ctx.path(raw)
            except Exception:
                continue
            key = str(p)
            if key in before:
                continue
            try:
                before[key] = p.read_text(errors="replace") if p.stat().st_size <= self.REVIEW_FILE else ""
            except FileNotFoundError:
                before[key] = None
            except OSError:
                before[key] = ""

    def _turn_diff(self, base: str = "") -> str:
        """What this turn's edits changed, as a unified diff, file by file; paths relative to base (the working folder,
        or the sandbox's, which the reviewer sees as its own) when they are in it."""
        import difflib
        parts, total = [], 0
        for path, old in (self.__dict__.get("_before") or {}).items():
            p = Path(path)
            try:
                new = p.read_text(errors="replace") if p.exists() and p.stat().st_size <= self.REVIEW_FILE else ("" if p.exists() else None)
            except OSError:
                new = ""
            if old == new:
                continue
            shown = os.path.relpath(path, base) if base and (path + "/").startswith(base.rstrip("/") + "/") else path
            if old is None:
                head = f"(new file) {shown}"
            elif new is None:
                head = f"(deleted) {shown}"
            else:
                head = shown
            def lines(t):                     # a last line without its newline would run into the next diff line
                ls = (t or "").splitlines(True)
                if ls and not ls[-1].endswith("\n"):
                    ls[-1] += "\n\\ No newline at end of file\n"
                return ls
            d = "".join(difflib.unified_diff(lines(old), lines(new), f"a/{shown}", f"b/{shown}", n=3))
            if not d:
                d = f"{head}: changed (too large to show here; Read it)\n"
            parts.append(d if total + len(d) <= self.REVIEW_DIFF else f"{head}: changed (diff left out for length; Read it)\n")
            total += len(parts[-1])
        return "".join(parts)

    def _turn_task(self) -> str:
        """What the user asked in this turn: their message(s) that started it."""
        at = self.__dict__.get("_turn_at", len(self.session.events))
        asked = []
        for e in reversed(self.session.events[:at]):
            if e["kind"] == "user" and not e.get("brief"):
                asked.append(e.get("text") or "")
            elif e["kind"] not in ("note", "react", "settings"):
                break
        for e in self.session.events[at:]:           # what the user added while it worked
            if e["kind"] == "user" and not e.get("brief"):
                asked.insert(0, e.get("text") or "")
        return "\n\n".join(reversed([a for a in asked if a.strip()])).strip()

    def _turn_steps(self, limit: int = 40) -> str:
        """The turn's calls other than edits, one short line each (a command, a browser check, a search): the reviewer
        sees the diff, and this says what was run and checked besides."""
        at = self.__dict__.get("_turn_at", len(self.session.events))
        out = []
        for e in self.session.events[at:]:
            if e["kind"] != "assistant":
                continue
            for c in e.get("content") or []:
                if c.get("type") != "tool_use" or c["name"] in ("Edit", "MultiEdit", "Write", "ApplyPatch", "TodoWrite"):
                    continue
                i = c.get("input") or {}
                if c["name"] == "Browser" and i.get("action") == "steps":
                    what = " → ".join(str(st.get("action", "")) + (" " + str(st.get("url")) if st.get("url") else "")
                                      for st in i.get("steps") or [] if isinstance(st, dict))
                else:
                    what = i.get("command") or i.get("url") or i.get("pattern") or i.get("file_path") or i.get("query") \
                        or i.get("action") or ""
                out.append(f"- {c['name']}: {' '.join(str(what).split())[:160]}")
        return "\n".join(out[-limit:])

    def _review(self) -> bool:
        """At the end of a turn that changed files: a read-only subagent, in a fresh context, gets only the user's request
        and the diff, and says whether the change does what was asked. Problems go back to the agent for one round of
        fixing (True: the turn goes on). Off with the chat's setting review: false."""
        if self.kind != "main" or self.cancel.is_set() or self.live_turn() or self.session.meta.get("review") is False:
            return False
        if self.top.session.meta.get("daydream") or getattr(self, "_reviewed", None) is self.thread:
            return False
        if any(c.busy and c.cancel is not self.cancel for c in self.m.children_of(self)) or self.procs.running():
            return False                          # work still running: not finished yet
        ctx = Context(session=self.session, cwd=self.cwd, call_id=f"review-{uuid.uuid4().hex[:8]}", cancelled=self.cancel,
                      agent=self, sandbox=self.sandbox)
        try:
            base = str(ctx.path("."))
        except Exception:
            base = self.cwd
        diff = self._turn_diff(base)
        if not diff:
            return False
        self._reviewed = self.thread
        task = self._turn_task() or "(the request is earlier in the chat; judge the change on its own terms)"
        prompt = (
            "You are reviewing a change another agent just made, as an independent reviewer. You see only what the user "
            "asked and the diff. Check, reading the changed files and anything they use as needed:\n"
            "- Does the change do what the user asked, all of it? Anything asked for that is missing?\n"
            "- Bugs: wrong logic, broken edge cases, typos in names, code that cannot run, files left half-edited.\n"
            "- Anything it changed or deleted that it should not have.\n"
            "- Where doing exactly what the user wrote cannot achieve what they said they want (a formula that does not "
            "compute what they named, steps that contradict each other), report it: the user should at least be told.\n"
            "Judge only real problems that matter to the user's request, not style or taste. Do not change any files.\n\n"
            "Answer in this form. First line: exactly OK if nothing must change, or exactly ISSUES. If ISSUES, then a short "
            "numbered list: each problem with its file and line, and what is wrong. Nothing else.\n\n"
            f"<user_request>\n{task[:8000]}\n</user_request>\n\n<diff>\n{diff}\n</diff>"
            + (f"\n\n<other_steps>\n{steps}\n</other_steps>\nThese are the other steps the agent took this turn (commands, "
               "checks, screenshots). You can't see their output: count a listed step as done, and judge the changed "
               "files, not whether a listed check happened." if (steps := self._turn_steps()) else ""))
        self._state("tools")
        self.session.add("note", to_model=False, review="running", text="Reviewing this turn's changes…")
        try:
            res = self.run_subagent(ctx, "Review the changes", prompt, "explore")
        except Exception as e:                    # a review never costs the turn
            print(f"review failed: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            self.session.add("note", to_model=False, review="failed", text="The review of this turn's changes didn't finish.")
            return False
        text = res.content if isinstance(res.content, str) else ""
        text = re.sub(r"\n*\[subagent \S+; continue it with Agent session_id\]\s*$", "", text).strip()
        sid = (res.display or {}).get("session", "")
        if res.is_error or not text:
            self.session.add("note", to_model=False, review="failed", text="The review of this turn's changes didn't finish.")
            return False
        first = text.split("\n", 1)[0].strip().strip("*#: ").upper()
        findings = text.split("\n", 1)[1].strip() if "\n" in text else ""
        if first.startswith("OK") or (not first.startswith("ISSUES")) or not findings:
            self.session.add("note", to_model=False, review="ok", review_session=sid,
                             text="An independent review of this turn's changes found no problems.")
            return False
        self.session.add("note", to_model=True, review="issues", review_session=sid, review_findings=findings,
                         text="an independent reviewer (a fresh subagent shown only the user's request and your diff) "
                              "checked your changes and reported:\n\n" + findings + "\n\nFix each real problem now. If a "
                              "point is wrong, say so in one line and leave it. Then give your answer again, briefly.")
        return True

    GOAL_MET, GOAL_ASK = re.compile(r"\bGOAL MET\b"), re.compile(r"\bNEED USER\b")

    def _finish_todos(self):
        """A turn that ended on its own with only the last step still under way did that step: ticked, so the list ends
        done (and leaves the screen) rather than one short. Not after Stop, nor with steps still pending."""
        todos = self.session.meta.get("todos") or []
        if self.kind != "main" or self.cancel.is_set() or not todos:
            return
        if any(c.busy and c.cancel is not self.cancel for c in self.m.children_of(self)) or self.procs.running():
            return                               # work it left running in the background isn't done yet
        if any(t.get("status") == "pending" for t in todos):
            return
        now = [t for t in todos if t.get("status") == "in_progress"]
        if len(now) == 1:
            now[0]["status"] = "completed"
            self.session.set(todos=[dict(t) for t in todos])

    def _todo_close(self) -> bool:
        """The turn ended with its answer while the user's task list still shows steps open (a model ticks a few at the end
        and forgets the rest, and the list sits there half done): asked once to square it, ticking what it did and
        cancelling what it skipped. True when the turn goes on for that one call."""
        todos = self.session.meta.get("todos") or []
        open_ = [i for i, t in enumerate(todos, 1) if t.get("status") not in ("completed", "cancelled")]
        if self.kind != "main" or not open_ or self.cancel.is_set() or self.live_turn():
            return False
        if getattr(self, "_closed_turn", None) is self.thread:
            return False                           # asked once this turn: it said what it meant to
        if any(c.busy and c.cancel is not self.cancel for c in self.m.children_of(self)) or self.procs.running():
            return False                           # work still running: those steps aren't done yet
        self._closed_turn = self.thread
        steps = "; ".join(f'"{todos[i - 1].get("content", "")}"' for i in open_)
        self.session.add("note", to_model=True, background="nudge", closing=True, text=(
            f"your answer is in, but the user's task list still shows these open: {steps}. Call TodoWrite once now with "
            "the whole list: status completed for each step you did, cancelled for each you skipped or no longer need. "
            "Write nothing else: your answer already stands."))
        return True

    def _closing_done(self, calls) -> bool:
        """The step after _todo_close called only TodoWrite: the turn is over (asked again, it would answer again)."""
        return (getattr(self, "_closed_turn", None) is self.thread and bool(calls)
                and all(c["name"] == "TodoWrite" for c in calls))

    def _todo_nudge(self, calls, step) -> list[str]:
        """Models skip the to-do list the user watches; past a few calls without one, or long without an update, say so.
        Counted per turn (a new turn has a new thread)."""
        st = getattr(self, "_nudge", None)
        if st is None or st.get("turn") is not self.thread:
            st = self._nudge = {"turn": self.thread, "work": 0, "since": 0, "asked": False}
        if self.kind != "main" or self.live_turn():       # live voice: a spoken chat, no list to keep
            return []
        for c in calls:
            if c["name"] == "TodoWrite":
                st["since"] = 0
            elif c["name"] not in Repeats.UNTRACKED:
                st["work"] += 1
                st["since"] += 1
        todos = self.session.meta.get("todos") or []
        open_ = [t for t in todos if t.get("status") not in ("completed", "cancelled")]
        if not open_ and not st["asked"] and st["work"] >= 3 and not any(c["name"] == "TodoWrite" for c in calls):
            st["asked"] = True
            return ["this is turning into multi-step work and the user can't see a plan: write a TodoWrite list now (the "
                    "steps done so far as completed, the one under way in_progress, the rest pending), then keep it current "
                    "as you go. Skip this only if you are about to finish."]
        if open_ and st["since"] >= 3:
            st["since"] = 0
            now = next((t["content"] for t in open_ if t.get("status") == "in_progress"), open_[0]["content"])
            return [f"the user's task list still shows \"{now}\" under way. If that step is done, tick it now: TodoWrite "
                    "{advance: true} (with your next call). The user watches it tick step by step, not all at the end."]
        return []

    def goal_check(self, reply) -> bool:
        """At the end of a turn with a /goal on: done if the reply says GOAL MET, paused if NEED USER; else
        the model is asked to check the goal and carry on, with no limit on rounds: it runs until the model says it is met
        or the user stops it. True when the turn goes on."""
        g = self.session.meta.get("goal")
        if self.kind != "main" or not g or g.get("status") != "active":
            return False
        said = "\n".join(b.get("text", "") for b in reply.content if b.get("type") == "text")
        # GOAL MET said anywhere in this round counts: a background command finishing after it wakes the model for one
        # more short reply ("that was the test exiting") that doesn't repeat it, and that last reply alone isn't the verdict
        this_round = [said]
        for e in reversed(self.session.events):
            if e["kind"] == "user" or (e["kind"] == "note" and re.match(r"goal check \d|The user set a goal", e.get("text") or "")):
                break
            if e["kind"] == "assistant":
                this_round.append("\n".join(b.get("text", "") for b in e.get("content") or [] if b.get("type") == "text"))
        started = g.get("round") or g.get("taken")    # the model has had the goal for a turn: its verdict counts
        if started and any(self.GOAL_MET.search(t) for t in this_round):
            self.session.set(goal={**g, "status": "met", "done": time.time()})
            return False
        if started and self.GOAL_ASK.search(said):
            self.session.set(goal={**g, "status": "waiting"})
            return False
        if g.get("fresh"):                  # set while this turn was under way: news to the model, not yet a check
            self.session.set(goal={**{k: v for k, v in g.items() if k != "fresh"}, "taken": True})
            self.session.add("note", to_model=True, goal_check=0, goal=g["text"], text=(
                f"The user set a goal while you were working: {g['text']}\n"
                "Work on this until it is fully done and checked. After each turn you'll be asked whether it is met; "
                "keep going until it is."))
            return True
        n = int(g.get("round") or 0) + 1
        self.session.set(goal={**g, "round": n})
        self.session.add("note", to_model=True, goal_check=n, goal=g["text"], text=(
            f"goal check {n}. The goal: {g['text']}\n"
            "Is it fully met? Check it for real (run the tests, the build or the program, read the result) rather than "
            "assume. If it is met and checked, end your reply with a last line GOAL MET and what shows it. If you cannot "
            "go on without the user (a decision, access, something only they know), end with NEED USER and your "
            "question. Otherwise keep working on what is left now."))
        return True

    def live_turn(self) -> bool:
        """The turn answers a message said in live voice: spoken as it is written, so it thinks only briefly first. Not
        "none": with no thinking, the model writes its reasoning into the reply instead, and that would be said aloud."""
        last = next((e for e in reversed(self.session.events) if e["kind"] == "user"), None)
        return bool(last and last.get("live")) and self.kind == "main"

    AUTO_LEVELS = ("low", "medium", "high", "max")
    AUTO_EXAMPLES = {"off": ["thanks!", "hi", "ok cool"],                # what each answer of the rater means, by example
                     "low": ["what does HTTP stand for", "capital of Japan?", "rename this file to notes.txt"],
                     "high": ["write a python function that parses dates, with tests", "why is my build failing? here's the log",
                              "summarize this report and list the risks"],
                     "max": ["prove that the square root of 2 is irrational", "solve this logic puzzle about wrongly labelled boxes",
                             "think harder: 5+5", "design the database schema for a booking app, carefully"]}
    AUTO_NEAREST = {"off": ("none", "minimal", "low"), "low": ("low", "minimal", "medium"),     # the rater's word -> the
                    "high": ("high", "medium", "xhigh", "max"), "max": ("max", "xhigh", "high")}  # model's own level

    def _auto_pick(self):
        """Thinking on Auto: before the model starts on a new message (and so before it has thought at all), one short
        call without thinking judges how hard the message is, and the turn starts at that level. The model can still
        change it as it goes (harness/tools/thinking.py). Shown in the chat as a line of its own (a thinking_level event,
        never sent to the model)."""
        m = self.session.meta
        if self.kind != "main" or m.get("effort") != "auto" or m.get("auto_effort") or m.get("daydream") or self.live_turn():
            return
        last = self.session.events[-1] if self.session.events else None
        if not last or last["kind"] != "user" or last.get("research"):
            return
        try:
            self._state("thinking")
            said = (last.get("text") or "")[-6000:]
            have = [x["value"] for x in (self.m.model.thinking_levels().get("levels") or [])] or list(self.AUTO_LEVELS)
            reply = self.m.model.stream(model=self._model(), system=(
                "You sort messages by how much thinking they need before they are answered. Reply with exactly one word: "
                "off, low, high or max. Never answer the message.\n\n"
                + "\n".join(f"{k}: " + " | ".join(v) for k, v in self.AUTO_EXAMPLES.items())
                + "\n\nAnything asking to think harder or more carefully is max. Any puzzle, riddle, proof or maths beyond "
                "simple arithmetic is max. Code or multi-step work is high. Unsure between two: pick the higher."),
                messages=[{"role": "user", "content": [{"type": "text", "text": f"Message: {said}\nLevel:"}]}],
                tools=[], max_tokens=6, on_event=lambda k, d: None, cancelled=self.cancel.is_set,
                extra={"output_config": {"effort": "none"}})
            word = " ".join(b.get("text", "") for b in reply.content if b.get("type") == "text").strip().lower()
            pick = next((w for w in self.AUTO_NEAREST if re.match(rf"\W*{w}\b", word)), None)
            lv = next((v for v in self.AUTO_NEAREST.get(pick, ()) if v in have), None)
        except Exception:
            return                                # a pick is extra: the turn goes on at the default
        if lv and not self.cancel.is_set():
            was = m.get("auto_last")                  # said in the chat only when it changes from the last message's
            self.session.set(auto_effort=lv, auto_last=lv)
            if lv != was:
                self.session.add("thinking_level", level=lv, auto=True)

    def _auto_reset(self):
        """Thinking on Auto: a new message from the user starts again at the model's default (harness/tools/thinking.py)."""
        if self.session.meta.get("auto_effort") and not self.session.meta.get("daydream"):   # its brief is not the user
            self.session.set(auto_effort=None)

    def _extra(self) -> dict:
        last = next((e for e in reversed(self.session.events) if e["kind"] == "user"), None)
        effort = self.session.meta.get("effort")
        if effort == "auto":                         # Thinking on Auto: the level the agent chose for this message, else the default
            effort = self.session.meta.get("auto_effort") or None
        effort = "low" if self.live_turn() else "high" if last and last.get("research") else effort
        return {"output_config": {"effort": effort}} if effort else {}

    def _account(self, reply):
        u = reply.usage or {}
        tot = self.session.meta.get("usage") or {"input": 0, "output": 0, "cached": 0, "calls": 0}
        tot["input"] += int(u.get("input_tokens") or 0)
        tot["output"] += int(u.get("output_tokens") or 0)
        tot["cached"] += int(u.get("cache_read_input_tokens") or 0)
        tot["calls"] += 1
        ctx = int(u.get("input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0) + int(u.get("output_tokens") or 0)
        self.session.set(usage=tot, context_used=ctx)

    def _run_calls(self, calls: list[dict]):
        """Every call of one reply at once (the ones that change files in order); each result is logged as it finishes."""
        def one(call):
            tool = BY_NAME.get(call["name"])
            ctx = Context(session=self.session, cwd=self.cwd, call_id=call["id"], cancelled=self.cancel, agent=self,
                          sandbox=self.sandbox)
            started = time.time()
            self.session.emit("tool_start", {"id": call["id"], "name": call["name"]})
            try:
                if tool is None or tool not in self.tools():
                    raise ToolError(f"there is no tool {call['name']}; the tools are: {', '.join(t.name for t in self.tools())}")
                inp = call.get("input") or {}
                if "_unparsed" in inp:
                    if call["id"] in getattr(self, "_cut", ()):
                        n = int(self.session.meta.get("max_tokens") or REPLY_TOKENS)
                        raise ToolError(f"your reply reached its length limit ({n} tokens) in the middle of this call, so its "
                                        "arguments were cut off and nothing ran. Send big content in parts, each well under "
                                        "the limit: Write the first part, then add the rest with Bash (cat >> file) or Edit; "
                                        "or give it in the chat, where a long reply carries on by itself.")
                    raise ToolError(unparsed_hint(inp["_unparsed"]))
                inp = check_input(tool, inp)
                if not self.sandbox and hasattr(self, "_scratch"):
                    inp = Agent._own_sandbox(self, inp)
                ok, why = self.permit(ctx, tool, inp)
                if not ok:
                    res = Result(f"Not run: {why}", is_error=True, display={"denied": True})
                elif self.cancel.is_set():
                    res = Result("not run: stopped by the user", is_error=True)
                elif tool.name == "Bash" and guard.PLACEHOLDER.search(inp.get("command") or ""):
                    raise ToolError("this command has a [REDACTED:…] placeholder in it: that's not the real value (the guard "
                                    "hid it), and writing it anywhere would replace the real secret. Leave that value alone, "
                                    "refer to it by where it's kept, or ask the user")
                elif tool.kind == "edit" and guard.writes_placeholder(inp):
                    raise ToolError("this writes a [REDACTED:…] placeholder into a file: it would replace the real secret "
                                    "with that text. Leave the secret's line as it is (edit around it), or ask the user")
                else:
                    if tool.kind == "edit" and getattr(self, "kind", "") == "main":   # the review's "before"
                        Agent._keep_before(self, ctx, call["name"], inp)
                    res = tool.run(ctx, inp)
                    if tool.kind == "edit" and not res.is_error and isinstance(res.content, str):
                        self._check_edit(ctx, call["name"], inp, res)
                    if self.cancel.is_set() and tool.kind in ("exec", "edit"):   # Stop came while it ran
                        cut = ("\n\n[Stopped by the user while this call was running: it may have done some or all of its "
                               "work. Check what it changed before running it again.]")
                        if isinstance(res.content, str):
                            res.content += cut
                        else:
                            res.content = list(res.content) + [{"type": "text", "text": cut.strip()}]
            except ToolError as e:
                res = Result(f"Error: {e}", is_error=True)
            except Exception as e:
                res = Result(f"Error: {type(e).__name__}: {e}", is_error=True)
            # from when the model began writing the call (a long Memory note or file takes a while), not just its run
            began = min(started, (getattr(self, "_began", None) or {}).get(call["id"], started))
            res.display["seconds"] = res.display.get("seconds", round(time.time() - began, 2))
            try:                                   # the output guard (harness/guard.py): injections noted, secrets hidden
                res.content, note, seen = guard.check(call["name"], res.content, call.get("input") or {})
                if note:
                    if isinstance(res.content, str):
                        res.content = f"[{note}]\n\n{res.content}"
                    else:
                        res.content = [{"type": "text", "text": f"[{note}]"}] + list(res.content)
                    res.display["guard"] = seen
                    if seen.get("injection"):
                        if not self.top.session.meta.get("guarded"):
                            self.top.session.set(guarded=True)   # kept with the chat: from now on this chat's memory changes are shown to the user first
            except Exception as e:                 # never stops a call; said, so a dead guard doesn't pass for a working one
                print(f"guard: {type(e).__name__}: {e}", flush=True)
            self.session.emit("tool_done", {"id": call["id"]})
            self._note_failure(call, tool, res)
            self.session.add("tool_result", tool_use_id=call["id"], name=call["name"], content=res.content,
                             is_error=res.is_error, display=res.display)

        if len(calls) == 1:
            one(calls[0])
            return
        # the calls that change files go one after another, in the order written (two Edits of one file: the second
        # sees the first's change); the rest run at once beside them
        edits = [c for c in calls if getattr(BY_NAME.get(c["name"]), "kind", "") == "edit"]
        rest = [c for c in calls if c not in edits]
        jobs = ([lambda: [one(c) for c in edits]] if len(edits) > 1 else [lambda c=c: one(c) for c in edits]) \
            + [lambda c=c: one(c) for c in rest]
        with ThreadPoolExecutor(max_workers=min(len(jobs), 8)) as ex:
            list(ex.map(lambda j: j(), jobs))

    def _note_failure(self, call: dict, tool, res: Result):
        """The failure log (harness/failures.py): an error is logged with its call; the calls after it are added to it,
        until the same tool works again (fixed) or the turn ends without that (not fixed: _turn)."""
        try:                                    # bookkeeping: it never stops a turn (said in the log instead)
            with self.__dict__.setdefault("_failing_lock", threading.Lock()):   # calls finish in parallel threads
                self._note_failure_locked(call, tool, res)
        except Exception as e:
            print(f"failure log: {type(e).__name__}: {e}", flush=True)

    def _note_failure_locked(self, call: dict, tool, res: Result):
        open_ = self.__dict__.setdefault("_failing", {})        # tool name -> [failure id, calls logged after it]
        name = call["name"]
        what = tool.summary(call.get("input") or {}) if tool else ""
        for n, f in list(open_.items()):
            if f[1] < 5:
                failures.then(f[0], f"{name}: {what}" + (" (failed too)" if res.is_error else ""))
                f[1] += 1
            if (n == name or {n, name} <= FILE_EDITS) and not res.is_error:   # Edit failing, MultiEdit then working: fixed
                failures.ended(f[0], True, f"{name} worked on a later try: {what}")
                open_.pop(n, None)
        d = res.display or {}
        if res.is_error and not d.get("denied") and not self.cancel.is_set():
            err = res.content if isinstance(res.content, str) else " ".join(b.get("text", "") for b in res.content if isinstance(b, dict))
            if name in open_ or (name in FILE_EDITS and open_.keys() & FILE_EDITS):
                return                                          # the same tool failing again: one failure, its steps above
            if name == "WebFetch" and re.match(r"(Error: )?HTTP 4(0[1-4]|10|29) from ", err):
                return                                          # the site's own answer (no such page, no bots): not ours
            if re.search(r"is outside the sandbox; work under |on this chat's access step, other chats are hidden", err):
                return                                          # a limit the user set, its way round said: not a fault
            open_[name] = [failures.failed(self.session, "tool", err, tool=name, args=call.get("input") or {}, what=what), 0]

    def _end_failures(self, why: str):
        for f in (self.__dict__.pop("_failing", None) or {}).values():
            failures.ended(f[0], False, why)

    def _check_edit(self, ctx: Context, name: str, inp: dict, res: Result):
        """The edited files checked (harness/checks.py): what they find joins the edit's result, for the model to fix."""
        from harness import checks
        notes, problems = [], 0
        root = str(ctx.path(".")) if self.sandbox else self.cwd
        for raw in permissions._paths(name, inp)[:10]:
            try:
                note, n = checks.after_edit(ctx.path(raw), root)
            except Exception:                       # a check never costs the edit
                continue
            if note:
                notes.append(note)
                problems += n
        page_errs = self._check_pages(ctx, name, inp)
        if page_errs[0]:
            notes.append(page_errs[0])
            problems += page_errs[1]
        if notes:
            res.content += "\n\n" + "\n\n".join(notes)
        if problems:
            res.display["problems"] = problems

    def _check_pages(self, ctx: Context, name: str, inp: dict) -> tuple[str, int]:
        """An edited web page (or a script or stylesheet one uses) opened as the user will see it, its console read
        (harness/pagecheck.py): the model hears of a script that throws without being asked to look."""
        from harness import pagecheck
        import urllib.parse
        try:
            paths = [ctx.path(raw) for raw in permissions._paths(name, inp)[:10]]
        except Exception:
            return "", 0
        pages = pagecheck.pages_for(paths)
        if not pages:
            return "", 0
        base = f"http://127.0.0.1:{os.environ.get('BASALT_AGENT_PORT', '8081')}/api/sessions/{self.session.id}/view"
        found = {}
        for page in pages:
            shown = ctx.shown(page)
            try:
                found[shown] = pagecheck.check(page, base + urllib.parse.quote(shown), base + "/")
            except Exception as e:                  # a check never costs the edit
                print(f"page check of {page} failed: {e}", file=sys.stderr, flush=True)
        return pagecheck.note(found)

    # ---- subagents ----
    def run_subagent(self, ctx: Context, description: str, prompt: str, kind: str, background: bool = False,
                     session_id: str = "") -> Result:
        if session_id:                                       # a follow-up to a subagent of this session
            child = self.m.get(session_id)
            if child is None or child.session.meta.get("parent") != self.session.id:
                raise ToolError(f"no subagent {session_id} of this session")
            if child.busy:
                raise ToolError(f"subagent {session_id} is still working; Wait for it")
        else:
            child_s = self.m.store.create(title=description, cwd=self.cwd, sandbox=bool(self.sandbox), mode=self.mode,
                                          model=self.session.meta.get("model"), parent=self.session.id, hidden=True,
                                          kind=kind, style=self.session.meta.get("style"),   # Ponytail carries to its code
                                          call=ctx.call_id)          # the Agent step that started it: the page links its card
            child = self.m.attach(child_s, kind="explore" if kind == "explore" else "general", parent=self)
        cs = child.session
        self.session.emit("subagent", {"id": ctx.call_id, "session": cs.id, "description": description})
        cs.add("user", text=prompt, images=[], brief=True)      # from the agent that started it, not the user
        if background:
            def go():
                child.cancel.clear()
                child._turn()
                text, err = self._report(cs)
                self.notify(f"Subagent {cs.id} ({description}) finished. " +
                            (f"Its report:\n{text}" if text else f"It ended without a report{': ' + err if err else ''}."),
                            kind="subagent", ref=cs.id)
            child.thread = threading.Thread(target=go, name=f"agent-{cs.id}", daemon=True)
            child.thread.start()
            return Result(f"Subagent {cs.id} started in the background. You will be told when it finishes (use Wait "
                          "to wait for it; don't poll). Send it follow-ups with Agent session_id.",
                          display={"session": cs.id, "background": True})
        child.cancel = self.cancel                # Stop reaches the subagent
        child._turn()
        text, err = self._report(cs)
        if not text:
            return Result(f"The subagent ended without a report{': ' + err if err else ''}.", is_error=True,
                          display={"session": cs.id})
        u = cs.meta.get("usage") or {}
        return Result(text + f"\n\n[subagent {cs.id}; continue it with Agent session_id]",
                      display={"session": cs.id, "steps": u.get("calls"), "tokens": u.get("output")})

    @staticmethod
    def _report(cs: Session) -> tuple[str, str]:
        last = next((e for e in reversed(cs.events) if e["kind"] == "assistant"), None)
        text = "\n".join(b.get("text", "") for b in (last or {}).get("content", []) if b.get("type") == "text").strip()
        err = next((e["message"] for e in reversed(cs.events) if e["kind"] == "error"), "")
        return text, err

    # ---- a long conversation ----
    def context_report(self) -> dict:
        """What fills the context, measured by the server's own tokenizer: each part is what the prompt loses
        without it, so a template that drops old thinking shows it as nothing."""
        model = self._model()
        key = (len(self.session.events), model, self.mode, self.session.meta.get("compact_at"), self.cwd, len(self.tools()))
        if getattr(self, "_ctx_cache", (None,))[0] == key:
            return self._ctx_cache[1]                 # nothing changed since the last count: the same answer, at once
        count = lambda system, messages, tools: self.m.model.count(model=model, system=system, messages=messages,
                                                                    tools=tools, extra=self._extra())
        from concurrent.futures import ThreadPoolExecutor
        pool = ThreadPoolExecutor(1)                  # one at a time: the server counts them one by one anyway
        system = self._system(model)
        i_sk, i_in = system.find("\n# Skills\n"), system.find("\n# Project instructions from ")
        cut = [x for x in (i_sk, i_in) if x >= 0]
        base = system[:min(cut)] if cut else system
        with_skills = system[:i_in] if i_in >= 0 else system
        decl = [t.declaration() for t in self.tools()]
        one = [{"role": "user", "content": "."}]
        msgs = self.messages()
        f_base, f_skills, f_sys, f_all = (pool.submit(count, base, one, []), pool.submit(count, with_skills, one, []),
                                          pool.submit(count, system, one, []), pool.submit(count, system, one, decl))
        f_tools = [(d["name"], pool.submit(count, system, one, [d])) for d in decl]
        f_total = pool.submit(count, system, msgs, decl) if msgs else None
        c_base = f_base.result()
        c_skills = f_skills.result() - c_base
        c_sys = f_sys.result()
        c_tools_all = f_all.result()
        tools = sorted(({"name": n, "tokens": max(0, f.result() - c_sys)} for n, f in f_tools), key=lambda x: -x["tokens"])
        skill_rows = []
        if i_sk >= 0:
            for line in with_skills[i_sk:].splitlines():
                if line.startswith("- ") and ":" in line:
                    skill_rows.append({"name": line[2:].split(":", 1)[0], "tokens": max(1, len(line) // 4)})
        instr_rows = []
        if i_in >= 0:
            for chunk in system[i_in:].split("\n# Project instructions from ")[1:]:
                path = chunk.split("\n", 1)[0]
                instr_rows.append({"name": path, "tokens": max(1, len(chunk) // 4)})
        total = f_total.result() if msgs else c_tools_all
        c_msgs = max(0, total - c_tools_all)

        def without(drop):          # the messages with one kind of content emptied
            out = []
            for m in msgs:
                blocks = []
                for b in m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]:
                    nb = drop(m["role"], b)
                    if nb is not None:
                        blocks.append(nb)
                out.append({"role": m["role"], "content": blocks or [{"type": "text", "text": "."}]})
            return out
        summary = lambda b: b.get("type") == "text" and (b.get("text") or "").startswith("[Summary of the conversation so far]")
        kinds = {
            "user": lambda r, b: {**b, "text": "."} if r == "user" and b["type"] == "text" and not summary(b) else b,
            "images": lambda r, b: None if b["type"] == "image" else b,
            "replies": lambda r, b: {**b, "text": "."} if r == "assistant" and b["type"] == "text" else b,
            "thinking": lambda r, b: None if b["type"] == "thinking" else b,
            "calls": lambda r, b: {**b, "input": {}} if b["type"] == "tool_use" else b,
            "results": lambda r, b: {**b, "content": ""} if b["type"] == "tool_result" else b,
            "summary": lambda r, b: {**b, "text": "."} if summary(b) else b,
        }
        parts = {}
        if msgs:
            futs = {k: pool.submit(count, system, without(f), decl) for k, f in kinds.items()}
            for k, f in futs.items():
                parts[k] = max(0, total - f.result())
        pool.shutdown(wait=False)
        last = next((e for e in reversed(self.session.events) if e["kind"] == "compact"), None)
        limit = self.m.context_length(model)
        at = self.session.meta.get("compact_at")
        report = {"model": model, "max": limit, "total": total, "compact_at": at or "", "default_compact_at": COMPACT_AT,
                "system": c_base, "skills": c_skills, "instructions": max(0, c_sys - c_base - c_skills),
                "tools": max(0, c_tools_all - c_sys), "messages": c_msgs, "message_parts": parts,
                "tool_rows": tools, "skill_rows": skill_rows, "instruction_rows": instr_rows,
                "compacted": last["t"] if last else None, "max_reply": int(self.session.meta.get("max_tokens") or REPLY_TOKENS)}
        self._ctx_cache = (key, report)
        return report

    def btw(self, question: str, bid: str):
        """/btw: a side question answered from the conversation so far, with no tools, while a turn may still run. Shown as
        it streams and kept in the log as a "btw" event, which the conversation (messages()) never includes."""
        msgs = self.messages()
        if msgs and msgs[-1]["role"] == "user":           # the work's own turn ends; the question is a turn of its own
            msgs.append({"role": "assistant", "content": [{"type": "text", "text": "(The work goes on separately.)"}]})
        msgs.append({"role": "user", "content": [{"type": "text", "text": f"Side question: {question}"}]})
        system = prompts.BASE + ("\n\n# Side question\nThe user asked a side question (/btw) while the work goes on "
                                 "elsewhere. Answer only that question, briefly and directly, from the conversation above. "
                                 "Don't continue the task, plan next steps, or mention tools (you have none here). Nothing "
                                 "of this goes back into the conversation.")

        def on_event(kind, d):
            if kind == "delta" and d.get("type") == "text" and d.get("text"):
                self.session.emit("btw_delta", {"id": bid, "text": d["text"]})
        err = False
        try:
            reply = self.m.model.stream(model=self._model(), system=system, messages=msgs, tools=[], max_tokens=4000,
                                        on_event=on_event, cancelled=lambda: False)
            answer = "\n".join(b.get("text", "") for b in reply.content if b.get("type") == "text").strip() or "(no answer)"
        except Exception as e:
            answer, err = f"Could not answer: {e}", True
        self.session.add("btw", id=bid, question=question, answer=answer, is_error=err)

    def suggest(self):
        """The message the user would likely send next, guessed once a reply is done: shown greyed in their empty box,
        → takes it. One short call without thinking, on the conversation as it stands (its start is cached on the
        server); dropped the moment a new turn starts."""
        try:
            msgs = self.messages()
            if not msgs or msgs[-1]["role"] != "assistant":
                return
            msgs.append({"role": "user", "content": [{"type": "text", "text":
                "[Not from the user: guess what the user will type to you next. Reply with ONLY that message, written as "
                "they would type it, under 12 words, in plain words: no quotes, labels, code, markup or data. If the "
                "conversation is over or nothing natural "
                "follows, reply with exactly NONE.]"}]})
            system = self._system(self._model())
            reply = self.m.model.stream(model=self._model(), system=system, messages=msgs,
                                        tools=[t.declaration() for t in self.tools()], max_tokens=60,
                                        session=self.session.id,
                                        on_event=lambda k, d: None, cancelled=lambda: self.busy,
                                        extra={"output_config": {"effort": "none"}})
            if self.busy or reply.stop_reason == "cancelled":
                return
            text = " ".join(b.get("text", "") for b in reply.content if b.get("type") == "text").strip().strip('"\u201c\u201d')
            text = text.splitlines()[0].strip() if text else ""
            if text and len(text) <= 160 and not text.startswith("[") and not _not_a_guess(text):
                self.session.set(suggest=text)
        except Exception:
            pass                                 # a guess is extra: never an error in the chat

    def _held_note(self):
        """A message while the user holds the chat's browser (Take over): the agent knows, before its first step."""
        try:
            from harness import browser as br
            if getattr(br._open.get(self.session.id), "held", False):
                self.session.add("note", to_model=True, background="nudge", text=(   # for the model: not shown
                    "The user has taken over the browser and has control of it now. You can look (screenshot, snapshot, "
                    "find) but not click, type or go elsewhere until they press Hand back; if the request needs that, "
                    "say what you'd do and ask them to hand it back."))
        except Exception:
            pass

    def _close_browser(self):
        """The chat's browser goes when its turn does (a window of the user's Chrome would sit on their screen; the
        next turn opens one again in under a second, at the same page), unless the user has taken it over or the agent was
        asked to keep it open (keep_open)."""
        try:
            from harness import browser as br
            b = br._open.get(self.session.id)
            if b is None or getattr(b, "held", False) or getattr(b, "keep", False) or self.session.id in br._keep:
                return                          # taken over by the user, or kept open as they asked (idle: 10 minutes)
            try:
                url = b.js("location.href", 3) or ""
                if url.startswith(("http://", "https://")):
                    br._last[self.session.id] = (url, br.kind_of(b))
            except Exception:
                pass
            br.close(self.session.id)
        except Exception:
            pass

    def compact_now(self, focus: str = ""):
        """/compact between turns: the state goes back to idle however it ends, and a failure says why."""
        try:
            self.compact(self._model(), focus)
        except Exception as e:
            self.session.add("error", message=f"Could not summarize the conversation: {e}")
        finally:
            if not self.busy:
                self._state("idle")

    def maybe_compact(self, model: str):
        limit = self.m.context_length(model)
        used = self.session.meta.get("context_used") or 0
        at = self.session.meta.get("compact_at")
        if at == "off" or not limit or used < limit * (float(at) if at else COMPACT_AT):
            return
        self.compact(model)

    def compact(self, model: str, focus: str = ""):
        self._state("compacting")
        msgs = self.messages()
        msgs.append({"role": "user", "content": [{"type": "text", "text":
            "Summarize this conversation so far for yourself, to continue the work from the summary alone: the user's "
            "requests (quote the exact wording of the most recent), decisions made, files read and changed (paths), "
            "commands that matter and their results, errors and how they were fixed, the current state, and the next "
            "steps. Be complete and specific; no tool calls." + (f" Focus on: {focus}" if focus else "")}]})
        reply = self.m.model.stream(model=model, system=prompts.BASE, messages=msgs, tools=[], max_tokens=8000,
                                    cancelled=self.cancel.is_set)
        summary = "\n".join(b.get("text", "") for b in reply.content if b.get("type") == "text").strip()
        if summary:
            self.session.add("compact", summary=summary)
            self.session.set(context_used=0)


class Manager:
    """Every session's agent, made when first used."""

    def __init__(self, store: Store, model: Model):
        self.store = store
        self.model = model
        self.agents: dict[str, Agent] = {}
        self.closing = False                   # shutting down: turns park at their next step (Agent._park)
        self.lock = threading.Lock()
        self._ctx: dict[str, int] = {}
        self.on_turn_end = []
        self.on_user = []                      # a message from the user, in any chat (harness/daydream.py pauses)
        from harness.tools import shell
        self._adoptable = {}                   # background commands the last run left running: taken over below
        for pid_, r in shell.registry_load().items():
            if shell._start_time(r["pid"]) == r.get("start") and store.get(r.get("session", "")):
                self._adoptable[pid_] = r
            else:
                shell._registry_put(None, drop=pid_)
        resume: list[Session] = []
        for s in store.sessions.values():      # turns a restart cut off
            # a turn that was only waiting on the user's answer keeps its question: answering it carries on (Agent.resume)
            asks = [e for e in s.events if e["kind"] == "ask" and e.get("status") == "pending"]
            keep = bool(asks) and all(e.get("call") for e in asks) and not s.meta.get("parent")
            if keep:
                for e in asks:
                    s.update(e["seq"], resumable=True)
                s.set(state="idle", waiting=True)
            elif s.meta.get("state") not in (None, "idle"):
                if self._resumable(s):          # carried on below, once the agent is up
                    s.add("note", to_model=True, restart="resumed", text="the agent service restarted during this turn (an update or a "
                          "crash) and it carries on now: pick up where you left off. A call that was running when it "
                          "restarted may have been cut short, so check what it did before running it again.")
                    resume.append(s)
                else:
                    s.add("note", text="the agent service restarted; the turn under way was stopped", to_model=True, restart="stopped")
                s.set(state="idle", waiting=False)
            for ev in s.events:
                if ev["kind"] == "proc" and ev.get("state") == "running" and ev.get("id") not in self._adoptable:
                    s.update(ev["seq"], state="lost", ended=time.time())
                if ev["kind"] == "ask" and ev.get("status") == "pending" and not keep:
                    s.update(ev["seq"], status="cancelled")
        for pid_, r in self._adoptable.items():   # each to the chat the user sees (a subagent's, to the chat that started it)
            s = root = store.get(r["session"])
            while root.meta.get("parent") and store.get(root.meta["parent"]):
                root = store.get(root.meta["parent"])
            self.attach(root).procs.adopt(pid_, r, s)
        if resume:                             # after start-up, so the server is listening when they begin
            threading.Timer(2.0, lambda: [self.attach(s)._resume_cut() for s in resume]).start()

    @staticmethod
    def _resumable(s: Session) -> bool:
        """A main chat's turn cut by a restart carries on, at most twice for the same message: a turn that itself
        brings the agent down (out of memory) would otherwise go round and round."""
        if s.meta.get("parent") or s.meta.get("daydream"):
            return False                       # a subagent; a daydream carries on in the next quiet spell instead: its chat's turn carries on and decides what to do
        last = next((e["seq"] for e in reversed(s.events) if e["kind"] == "user"), -1)
        r = s.meta.get("resumed") or {}
        n = r.get("n", 0) + 1 if r.get("turn") == last else 1
        s.set(resumed={"turn": last, "n": n})
        return n <= 2

    def attach(self, s: Session, kind: str = "main", parent: Agent | None = None) -> Agent:
        with self.lock:
            a = self.agents.get(s.id)
            if a is None:
                a = Agent(self, s, kind=kind, parent=parent)
                self.agents[s.id] = a
            return a

    def get(self, sid: str) -> Agent | None:
        s = self.store.get(sid)
        return self.attach(s, kind=s.meta.get("kind", "main") if s.meta.get("parent") else "main") if s else None

    def children_of(self, agent: Agent) -> list[Agent]:
        return [a for a in self.agents.values() if a.parent is agent]

    def turn_ended(self, agent: Agent):
        for f in self.on_turn_end:
            try:
                f(agent)
            except Exception:
                pass

    def context_length(self, model: str) -> int:
        """The model's context, asked again after 30 seconds: a model reloaded with another size shows it."""
        got = self._ctx.get(model)
        if not got or time.time() - got[1] > 30:
            try:
                m = next((x for x in self.model.models() if x["id"] == model), {})
                got = self._ctx[model] = (int(m.get("context_length") or (m.get("meta") or {}).get("n_ctx") or 0), time.time())
            except (ModelError, OSError, ValueError):
                return got[0] if got else 0
        return got[0]

    def shutdown(self):
        """Turns are not stopped: each step is saved as it ends, so the next run carries them on (__init__). Messages
        still queued for a turn are saved into the chat, so the turn sees them then; commands running in the
        foreground end (the result says the agent restarted), background ones carry on for the next run to adopt."""
        self.closing = True
        for a in list(self.agents.values()):
            with a.lock:
                queued = [m for m in a.inbox if "text" in m]
                a.inbox = [m for m in a.inbox if "text" not in m]
                if queued:
                    a._drain(queued)
            a.procs.kill_foreground()
