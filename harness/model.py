"""The model: Basalt's Anthropic Messages API (/v1/messages), streamed. Tool calls come back held to their schemas by
the engine's grammar, so a call's input always parses."""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Iterator



def wire(body) -> bytes:
    """The request as UTF-8. Text cut in the middle of a two-part character (a page's 𝗯𝗼𝗹𝗱 letters, an emoji, sliced by
    a browser script) leaves half of it behind, which UTF-8 can't carry and the server refuses, failing the whole turn:
    a pair is joined back into its character and a lone half becomes \ufffd."""
    t = json.dumps(body, ensure_ascii=False)
    return t.encode("utf-16", "surrogatepass").decode("utf-16", "replace").encode()

class ModelError(Exception):
    pass


@dataclass
class Reply:
    content: list = field(default_factory=list)     # Anthropic content blocks: thinking, text, tool_use
    stop_reason: str | None = None
    usage: dict = field(default_factory=dict)
    timings: dict = field(default_factory=dict)
    think_seconds: dict = field(default_factory=dict)   # a thinking block's place in content: how long it took
    tool_began: dict = field(default_factory=dict)      # a tool call's id: when the model began writing it


SIDE = "basalt-agent-side"           # the slot shared by small requests of no chat's own (Model._req)


class Model:
    def __init__(self, base_url: str, key: str = ""):
        self.base_url = base_url.rstrip("/")
        self.key = key

    def _req(self, path: str, body: dict | None = None, timeout: float = 30, session: str = SIDE):
        req = urllib.request.Request(self.base_url + path, data=wire(body) if body is not None else None,
                                     headers={"Content-Type": "application/json"})
        if session and body is not None:
            # each chat in a slot of its own, pinned there, where its conversation is already read: a side request on
            # it (the guess at the next message) leaves a checkpoint the next turn doesn't continue, and unpinned the
            # turn would move to another slot and read the whole conversation again. Small requests of no chat's
            # (titles, Auto's level) share one slot rather than pushing a chat out of its own.
            req.add_header("X-Session-Id", session)
            req.add_header("X-Session-Conversations", "1")
        if self.key:
            req.add_header("Authorization", f"Bearer {self.key}")
        return urllib.request.urlopen(req, timeout=timeout)

    def _send(self, path: str, body: dict, timeout: float, session: str, cancelled: Callable[[], bool] = lambda: False,
              patience: float = 240):
        """A request that waits out a busy or restarting server: a 429 or 503 (a full queue, a model loading or
        waking) is tried again after the time it asks (its Retry-After, else a few seconds), as is a server that
        doesn't answer at all (restarting), for up to `patience` seconds; then the last error stands."""
        end = time.time() + patience
        while True:
            try:
                return self._req(path, body, timeout=timeout, session=session)
            except urllib.error.HTTPError as e:
                if e.code not in (429, 502, 503) or time.time() > end:
                    raise
                try:
                    wait = float(e.headers.get("Retry-After") or 3)
                except (TypeError, ValueError):
                    wait = 3
                e.close()
            except (urllib.error.URLError, ConnectionError) as e:
                if isinstance(e, urllib.error.URLError) and not isinstance(e.reason, (ConnectionError, OSError)) \
                        or time.time() > end:
                    raise
                wait = 2
            wait = max(1.0, min(wait, 20.0, end - time.time() + 1))
            stop = time.time() + wait
            while time.time() < stop:                     # a Stop while it waits ends the wait at once
                if cancelled():
                    raise ModelError("stopped while the model server was busy")
                time.sleep(0.25)

    def models(self) -> list[dict]:
        with self._req("/v1/models") as r:
            return json.load(r)["data"]

    def once(self, system: str, text: str, max_tokens: int = 40, timeout: float = 60) -> str:
        """One short reply, not streamed and without thinking: for small side jobs such as a session's title."""
        body = {"model": self.default_model(), "system": system, "max_tokens": max_tokens, "temperature": 0.3,
                "messages": [{"role": "user", "content": text}], "thinking": {"type": "disabled"}}
        with self._req("/v1/messages", body, timeout=timeout) as r:
            out = json.load(r)
        return "".join(b.get("text", "") for b in out.get("content") or [] if b.get("type") == "text").strip()

    def count(self, *, model: str, system: str, messages: list, tools: list, extra: dict | None = None) -> int:
        """The prompt's size in tokens, as the server renders it (nothing generated)."""
        body = {"model": model, "system": system, "messages": messages, **({"tools": tools} if tools else {}), **(extra or {})}
        with self._req("/v1/messages/count_tokens", body, timeout=60) as r:
            return int(json.load(r)["input_tokens"])

    def thinking_levels(self) -> dict:
        """The thinking levels the loaded model really has. The server lists every tier a client may name, aliases
        included (Qwen4's `medium` runs as its `high`), so each is rendered and tiers that make the same prompt are
        one level, named by the highest. Auto is the level a request naming none gets. Only the loaded model is
        asked: rendering for another would load it."""
        ms = self.models()
        m = next((x for x in ms if (x.get("status") or {}).get("value") == "loaded"), None)
        if not m:
            return {"model": None, "levels": [], "auto": None, "alias": {}}
        mid = m["id"]
        cache = self.__dict__.setdefault("_levels", {})       # this Model's own, by model id
        if mid in cache:
            return cache[mid]
        tiers = [t for t in ((m.get("reasoning") or {}).get("supported_efforts") or ["none"])]
        def render(effort):
            body = {"model": mid, "messages": [{"role": "user", "content": "hi"}]}
            if effort is not None:
                body["reasoning_effort"] = effort
            with self._req("/apply-template", body, timeout=30) as r:
                return json.load(r).get("prompt", "")
        names = {"max": "Max", "xhigh": "Max", "high": "High", "medium": "Medium", "low": "Low", "minimal": "Minimal", "none": "Off"}
        off = render("none")
        groups: dict[str, str] = {}           # prompt -> the tier that names it
        alias: dict[str, str] = {}
        for t in [x for x in ("max", "xhigh", "high", "medium", "low", "minimal") if x in tiers] + ["none"]:
            p = off if t == "none" else render(t)
            if p == off:
                alias[t] = "none"
                groups.setdefault(p, "none")
                continue
            groups.setdefault(p, t)
            alias[t] = groups[p]
        auto_prompt = render(None)
        auto = groups.get(auto_prompt)
        levels = [{"value": t, "label": names.get(t, t.title())} for t in dict.fromkeys(groups.values())]
        levels.sort(key=lambda l: ["none", "minimal", "low", "medium", "high", "xhigh", "max"].index(l["value"]))
        out = {"model": mid, "levels": levels, "alias": alias,
               "auto": names.get(auto, "On") if auto else ("On" if auto_prompt != off else "Off")}
        cache[mid] = out
        return out

    def default_model(self) -> str:
        ms = self.models()
        for m in ms:
            if m.get("status", {}).get("value") == "loaded":
                return m["id"]
        if not ms:
            raise ModelError("the model server lists no models")
        return ms[0]["id"]

    def stream(self, *, model: str, system: str, messages: list, tools: list, max_tokens: int = 32000,
               on_event: Callable[[str, dict], None] = lambda k, d: None, cancelled: Callable[[], bool] = lambda: False,
               extra: dict | None = None, session: str = SIDE) -> Reply:
        """One assistant message. session: the chat it belongs to, so each of its calls (and the next-message guess,
        which shares its start) lands in the slot that already holds it. on_event(kind, data) sees each piece as it arrives: ("block_start", {index, block}),
        ("delta", {index, type, text}) and ("block_stop", {index, block}) with the finished block."""
        body = {"model": model, "system": system, "messages": messages, "max_tokens": max_tokens, "stream": True}
        if tools:
            body["tools"] = tools
        body.update(extra or {})
        try:
            resp = self._send("/v1/messages", body, 900, session, cancelled)
        except urllib.error.HTTPError as e:
            text = _error_text(e)
            room = re.search(r"max_tokens \(at most (\d+) here\)", text)
            if not room or int(room.group(1)) < 256:
                m = re.search(r"prompt \((\d+) tokens\).*?the context \((\d+)\)", text)
                if m:
                    raise ModelError(f"{model} is loaded with a context of {int(m.group(2)):,} tokens, and this prompt alone "
                                     f"is {int(m.group(1)):,}. Load it with more context, use a model with more, or start "
                                     "a new session.") from None
                raise ModelError(text) from None
            # a model with a small context: the reply gets the room the prompt leaves (the server names it)
            body["max_tokens"] = int(room.group(1))
            try:
                resp = self._send("/v1/messages", body, 900, session, cancelled)
            except urllib.error.HTTPError as e2:
                raise ModelError(_error_text(e2)) from None
        except (urllib.error.URLError, OSError) as e:
            raise ModelError(f"the model server at {self.base_url} is not answering ({e})") from None
        reply, partial, started = Reply(), {}, {}
        with resp:
            for event, data in _sse(resp):
                if cancelled():
                    break
                t = data.get("type", event)
                if t == "message_start":
                    reply.usage.update(data.get("message", {}).get("usage") or {})
                elif t == "content_block_start":
                    i = data["index"]
                    blk = dict(data["content_block"])
                    if blk["type"] == "tool_use":
                        blk["_json"] = ""
                    partial[i] = blk
                    started[i] = time.time()
                    if blk["type"] == "tool_use" and blk.get("id"):
                        reply.tool_began[blk["id"]] = started[i]
                    on_event("block_start", {"index": i, "block": _public(blk)})
                elif t == "content_block_delta":
                    i, d = data["index"], data["delta"]
                    blk = partial.get(i)
                    if blk is None:
                        continue
                    if d["type"] == "text_delta":
                        blk["text"] = blk.get("text", "") + d["text"]
                        on_event("delta", {"index": i, "type": "text", "text": d["text"]})
                    elif d["type"] == "thinking_delta":
                        blk["thinking"] = blk.get("thinking", "") + d["thinking"]
                        on_event("delta", {"index": i, "type": "thinking", "text": d["thinking"]})
                    elif d["type"] == "input_json_delta":
                        blk["_json"] += d["partial_json"]
                        on_event("delta", {"index": i, "type": "input", "text": d["partial_json"]})
                    elif d["type"] == "signature_delta":
                        blk["signature"] = blk.get("signature", "") + d.get("signature", "")
                elif t == "content_block_stop":
                    i = data["index"]
                    blk = partial.pop(i, None)
                    if blk is None:
                        continue
                    if blk["type"] == "tool_use":
                        raw = blk.pop("_json")
                        try:
                            blk["input"] = json.loads(raw) if raw.strip() else (blk.get("input") or {})
                        except json.JSONDecodeError:
                            blk["input"] = {"_unparsed": raw}
                    if blk["type"] == "thinking":
                        reply.think_seconds[str(len(reply.content))] = round(time.time() - started.pop(i, time.time()), 1)
                    reply.content.append(blk)
                    on_event("block_stop", {"index": i, "block": blk, "seconds": reply.think_seconds.get(str(len(reply.content) - 1))})
                elif t == "message_delta":
                    reply.stop_reason = data.get("delta", {}).get("stop_reason") or reply.stop_reason
                    reply.usage.update(data.get("usage") or {})
                    reply.timings.update(data.get("timings") or {})
                elif t == "error":
                    raise ModelError((data.get("error") or {}).get("message") or json.dumps(data))
        for i in sorted(partial):                    # cut off (stopped): keep what came
            blk = partial[i]
            if blk["type"] == "tool_use":
                continue                              # a half-written call is never run
            reply.content.append(blk)
        if cancelled():
            reply.stop_reason = "cancelled"
        return reply

    def count_tokens(self, *, model: str, system: str, messages: list, tools: list) -> int | None:
        try:
            with self._req("/v1/messages/count_tokens", {"model": model, "system": system, "messages": messages,
                                                         "tools": tools}) as r:
                return json.load(r).get("input_tokens")
        except (urllib.error.URLError, OSError, ValueError):
            return None


def _public(blk: dict) -> dict:
    return {k: v for k, v in blk.items() if not k.startswith("_")}


def _error_text(e: urllib.error.HTTPError) -> str:
    try:
        j = json.loads(e.read())
        return f"HTTP {e.code}: {(j.get('error') or {}).get('message') or j}"
    except (ValueError, OSError):
        return f"HTTP {e.code}"


def _sse(resp) -> Iterator[tuple[str, dict]]:
    event, data = "", []
    for raw in resp:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            if data:
                try:
                    yield event, json.loads("\n".join(data))
                except ValueError:
                    pass
            event, data = "", []
        elif line.startswith(":"):
            continue
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
