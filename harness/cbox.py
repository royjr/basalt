"""Live voice's expressive voice: Chatterbox Multilingual in a worker of its own (harness/cbox_worker.py, run by
~/.basalt/voice/chatterbox/.venv on the GPU), started when live voice opens and kept running. Streamed: speak() hands
over the sound in pieces as it is made. One line at a time; cancel() stops the one being made at once.

Its languages (and the codes harness/web/app.js detects): ar da de el en es fi fr he hi it ja ko ms nl no pl pt ru sv
sw tr zh."""
from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path

HOME = Path.home() / ".basalt/voice/chatterbox"
PY = HOME / ".venv/bin/python"
LANGS = set("ar da de el en es fi fr he hi it ja ko ms nl no pl pt ru sv sw tr zh".split())

_lock = threading.Lock()                       # one line at a time: the reading side
_wlock = threading.Lock()                      # writes (a cancel comes from another thread, mid-line)
_proc: subprocess.Popen | None = None
_state = {"starting": False, "failed": "", "up": False}


def available() -> bool:
    return PY.exists() and any((HOME / f"models/t3_mtl23ls_{v}.safetensors").exists() for v in ("v3", "v2"))


def ready() -> bool:
    return bool(_state["up"] and _proc and _proc.poll() is None)


def _start():
    global _proc
    if _proc is None or _proc.poll() is not None:
        _state["up"] = False
        _proc = subprocess.Popen([str(PY), "-I", str(Path(__file__).with_name("cbox_worker.py"))],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        head = json.loads(_proc.stdout.readline() or b"{}")
        if not head.get("ready"):
            _proc.kill()
            _proc = None
            raise RuntimeError("the expressive voice did not start")
        _state["up"] = True


def warm():
    """Start it in the background (it takes about ten seconds); ready() says when it's up."""
    if not available() or ready() or _state["starting"]:
        return

    def go():
        _state["starting"] = True
        try:
            with _lock:
                _start()
            _state["failed"] = ""
        except Exception as e:
            _state["failed"] = str(e)
        finally:
            _state["starting"] = False
    threading.Thread(target=go, daemon=True).start()


def speak(rid: str, text: str, lang: str, ex: float, on_pcm, voice: str = "", mood: str = "") -> bool:
    """Says the line, calling on_pcm(bytes) with each piece (16-bit mono PCM, 24 kHz) as it's made. False if it
    couldn't (not up, or it failed); a cancelled line returns True with what was made so far already handed over."""
    text = text[:4000]                          # a line, not a book: past this the voice would run for many minutes
    from harness.saywords import tidy
    text = tidy(text)
    if not ready():
        return False
    with _lock:
        p = _proc
        if not p or p.poll() is not None:
            return False
        try:
            with _wlock:
                p.stdin.write(json.dumps({"id": rid, "text": text, "lang": lang if lang in LANGS else "en",
                                          "ex": ex, "voice": voice, "mood": mood}).encode() + b"\n")
                p.stdin.flush()
            while True:
                head = json.loads(p.stdout.readline() or b"{}")
                if not head:
                    raise RuntimeError("the expressive voice stopped")
                if "pcm" in head:
                    data = p.stdout.read(head["pcm"])
                    if head.get("id") == rid:
                        on_pcm(data)
                    continue
                if head.get("id") != rid:      # the end of a line cancelled before: not this one
                    continue
                return not head.get("error")
        except (BrokenPipeError, ValueError, RuntimeError, OSError):
            p.kill()
            _state["up"] = False
            return False


def wav(text: str, lang: str, ex: float, voice: str = "", mood: str = "") -> bytes | None:
    """The whole line as a WAV file (read-aloud, one sentence at a time); None if it couldn't."""
    text = text[:4000]
    from harness.saywords import tidy
    text = tidy(text)
    import io
    import uuid
    import wave
    out = bytearray()
    if not speak("r-" + uuid.uuid4().hex[:10], text, lang, ex, out.extend, voice, mood) or not out:
        return None
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(bytes(out))
    return b.getvalue()


def cancel(rid: str):
    p = _proc
    if p and p.poll() is None:
        try:
            with _wlock:
                p.stdin.write(json.dumps({"cancel": rid}).encode() + b"\n")
                p.stdin.flush()
        except OSError:
            pass


def stop():
    """The agent is going: its worker goes with it, so the next run's starts on a free graphics card."""
    p = _proc
    if p and p.poll() is None:
        p.kill()
        p.wait(timeout=5)


def voices() -> list[str]:
    """The voices made for it (VOICES/<name>/base.wav), besides its own."""
    d = HOME / "voices"
    return sorted(p.parent.name for p in d.glob("*/base.wav")) if d.exists() else []
