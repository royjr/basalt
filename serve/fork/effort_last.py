"""Qwen4's reasoning effort, last rather than first (fork).

Qwen4's encoder states the effort in a system turn at the very start of the prompt. A chat whose level changes from one
message to the next (the agent's Thinking on Auto), or a side request on the same conversation with thinking off (its
guess at the user's next message), then differs from its first token, and the engine reads the whole conversation
again: hundreds of thousands of tokens in a long chat. Here a level other than the default (high) renders the
conversation as the default does and states the level in a short system turn right before the answer; the engine
leaves that last system turn out of its checkpoint (--tail-role-token, the system role), so the next request finds the
conversation read. On only when the engine runs with --tail-role-token (`ON`, set as the server starts it): without
it every request would leave a checkpoint ending in that turn, which no later request continues."""

from __future__ import annotations

from serve.models.qwen4_encoding import IM_START, THINK_C, THINK_O

ON = False


def segments(encoder, messages, tools, add_generation_prompt, enable_thinking, reasoning_effort, preserve_thinking):
    """The prompt's segments with the level last, or None to encode as the model's reference does."""
    if not ON or not add_generation_prompt:
        return None
    effort = encoder.normalize_thinking_controls(enable_thinking, reasoning_effort)
    if effort == "high":
        return None
    segs = encoder.encode(messages, tools, add_generation_prompt=False, enable_thinking=None, reasoning_effort=None,
                          preserve_thinking=preserve_thinking)
    encoder._render_system(segs, {"role": "system", "content": encoder.REASONING_INSTRUCTIONS[effort]}, None)
    encoder._sp(segs, f"{IM_START}assistant\n", "gen", trainable=False)
    encoder._sp(segs, THINK_O, "gen", trainable=False)
    if effort == "off":
        encoder._sp(segs, THINK_C, "gen", trainable=False)
    return segs


def configure(engine_words: list[str]) -> None:
    """On when the engine leaves a trailing turn out of its checkpoints."""
    global ON
    ON = "--tail-role-token" in engine_words
