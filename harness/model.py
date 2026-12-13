"""The model: Basalt's Anthropic Messages API (/v1/messages), streamed. Tool calls come back held to their schemas by
the engine's grammar, so a call's input always parses."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Iterator


class ModelError(Exception):
    pass


@dataclass
class Reply:
    content: list = field(default_factory=list)     # Anthropic content blocks: thinking, text, tool_use
    stop_reason: str | None = None
    usage: dict = field(default_factory=dict)
    timings: dict = field(default_factory=dict)


class Model:
    def __init__(self, base_url: str, key: str = ""):
        self.base_url = base_url.rstrip("/")
        self.key = key

    def _req(self, path: str, body: dict | None = None, timeout: float = 30):
        req = urllib.request.Request(self.base_url + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
        if self.key:
            req.add_header("Authorization", f"Bearer {self.key}")
        return urllib.request.urlopen(req, timeout=timeout)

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
               extra: dict | None = None) -> Reply:
        """One assistant message. on_event(kind, data) sees each piece as it arrives: ("block_start", {index, block}),
        ("delta", {index, type, text}) and ("block_stop", {index, block}) with the finished block."""
        body = {"model": model, "system": system, "messages": messages, "max_tokens": max_tokens, "stream": True}
        if tools:
            body["tools"] = tools
        body.update(extra or {})
        try:
            resp = self._req("/v1/messages", body, timeout=900)
        except urllib.error.HTTPError as e:
            text = _error_text(e)
            room = re.search(r"max_tokens \(at most (\d+) here\)", text)
            if not room or int(room.group(1)) < 256:
                raise ModelError(text) from None
            # a model with a small context: the reply gets the room the prompt leaves (the server names it)
            body["max_tokens"] = int(room.group(1))
            try:
                resp = self._req("/v1/messages", body, timeout=900)
            except urllib.error.HTTPError as e2:
                raise ModelError(_error_text(e2)) from None
        except (urllib.error.URLError, OSError) as e:
            raise ModelError(f"the model server at {self.base_url} is not answering ({e})") from None
        reply, partial = Reply(), {}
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
                    reply.content.append(blk)
                    on_event("block_stop", {"index": i, "block": blk})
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
