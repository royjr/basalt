"""Live voice's speech (POST /api/tts): Kokoro, in a worker process of its own (harness/tts_worker.py), started on the
first request and kept running. The worker runs in ~/.basalt/voice/.venv, which has kokoro-onnx; the model files are in
~/.basalt/voice/models. One sentence at a time: the page asks for each as the reply streams in."""
from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path

VENV_PY = Path.home() / ".basalt/voice/.venv/bin/python"
HOME = Path.home() / ".basalt/voice"
MODELS = HOME / "models"
VOICES = ("af_heart", "af_bella", "af_nicole", "am_michael", "am_fenrir", "bf_emma", "bm_george")

_lock = threading.Lock()
_proc: subprocess.Popen | None = None


def available() -> bool:
    return VENV_PY.exists() and (MODELS / "model.onnx").exists() and (MODELS / "voices.bin").exists()


def _worker() -> subprocess.Popen:
    global _proc
    if _proc is None or _proc.poll() is not None:
        _proc = subprocess.Popen([str(VENV_PY), str(Path(__file__).with_name("tts_worker.py"))],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        ready = json.loads(_proc.stdout.readline() or b"{}")
        if not ready.get("ready"):
            _proc.kill(); _proc = None
            raise RuntimeError("the voice did not start")
    return _proc


def speak(text: str, voice: str = "af_heart", speed: float = 1.0) -> bytes:
    """A WAV of the text, said by the voice."""
    if not available():
        raise RuntimeError("live voice is not installed (~/.basalt/voice)")
    text = " ".join((text or "").split())
    if not text:
        raise ValueError("text: nothing to say")
    if voice not in VOICES:
        voice = "af_heart"
    with _lock:
        p = _worker()
        try:
            p.stdin.write(json.dumps({"text": text, "voice": voice, "speed": speed}).encode() + b"\n")
            p.stdin.flush()
            head = json.loads(p.stdout.readline() or b"{}")
        except (BrokenPipeError, ValueError):
            p.kill()
            raise RuntimeError("the voice stopped; it restarts on the next request")
        if not head.get("ok"):
            raise RuntimeError(head.get("error") or "the voice failed")
        return p.stdout.read(head["bytes"])


def warm():
    """Start the worker in the background, so the first sentence of a live chat is not the one that waits for it."""
    if available():
        threading.Thread(target=lambda: _lock.acquire() and (_try_start(), _lock.release()), daemon=True).start()


def _try_start():
    try:
        _worker()
    except Exception:
        pass
