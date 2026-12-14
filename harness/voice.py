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
VOICES = ("af_heart", "af_bella", "af_nicole", "af_aoede", "af_kore", "af_sarah", "af_nova", "af_alloy", "af_sky",   # Kokoro's
          "af_jessica", "af_river", "am_michael", "am_fenrir", "am_puck", "am_echo", "am_eric", "am_liam", "am_onyx",  # English
          "am_adam", "am_santa", "bf_emma", "bf_isabella", "bf_alice", "bf_lily", "bm_george", "bm_fable", "bm_lewis",  # voices
          "bm_daniel")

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
    from harness.saywords import tidy
    text = tidy(text)
    if not available():
        raise RuntimeError("live voice is not installed (~/.basalt/voice)")
    text = " ".join((text or "").split())
    if not text:
        raise ValueError("text: nothing to say")
    if voice not in VOICES:
        voice = "af_heart"
    speed = min(2.0, max(0.5, float(speed or 1.0)))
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


# hearing: Silero VAD + Whisper on the GPU (harness/stt_worker.py), for live mode's echo-cancelled microphone
WHISPER = MODELS / "whisper-turbo"
_hlock = threading.Lock()
_hproc: subprocess.Popen | None = None
_hstate = {"starting": False, "failed": ""}


def can_hear() -> bool:
    return VENV_PY.exists() and (WHISPER / "model.bin").exists()


def _env():
    import os, glob
    env = dict(os.environ)
    libs = glob.glob(str(HOME / ".venv/lib/python*/site-packages/nvidia/*/lib"))   # cuBLAS and cuDNN, from the venv
    env["LD_LIBRARY_PATH"] = ":".join(libs + [env.get("LD_LIBRARY_PATH", "")]).strip(":")
    return env


def _hworker() -> subprocess.Popen:
    global _hproc
    if _hproc is None or _hproc.poll() is not None:
        _hproc = subprocess.Popen([str(VENV_PY), str(Path(__file__).with_name("stt_worker.py"))], env=_env(),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        _hstate["up"] = False
        ready = json.loads(_hproc.stdout.readline() or b"{}")
        if not ready.get("ready"):
            _hproc.kill(); _hproc = None
            raise RuntimeError("the hearing did not start")
        _hstate["up"] = True
    return _hproc


def hearing_ready() -> bool:
    return _hproc is not None and _hproc.poll() is None and _hstate.get("up", False)


def warm_hearing():
    """Start the hearing in the background (it takes ~10 s: the model, then the GPU's first run)."""
    if not can_hear() or hearing_ready() or _hstate["starting"]:
        return
    _hstate["starting"] = True

    def go():
        try:
            with _hlock:
                _hworker()
            _hstate["failed"] = ""
        except Exception as e:
            _hstate["failed"] = str(e)
        finally:
            _hstate["starting"] = False
    threading.Thread(target=go, daemon=True).start()


def hear(stream: str, pcm_b64: str, reset: bool = False, flush: bool = False, langs: list | None = None, opts: dict | None = None) -> list:
    """The events for one piece of a stream's audio (see stt_worker.py). Only once the hearing is up: never waits for it."""
    if not hearing_ready():
        raise RuntimeError("the hearing is not running")
    with _hlock:
        p = _hworker()
        try:
            p.stdin.write(json.dumps({"id": stream, "pcm": pcm_b64, "reset": reset, "flush": flush,
                                      **({"langs": langs} if langs is not None else {}),
                                      **{k: v for k, v in (opts or {}).items() if k in ("sens", "meter")}}).encode() + b"\n")
            p.stdin.flush()
            out = json.loads(p.stdout.readline() or b"{}")
        except (BrokenPipeError, ValueError):
            p.kill()
            raise RuntimeError("the hearing stopped")
    if not out.get("ok", False) and out.get("error"):
        raise RuntimeError(out["error"])
    return out.get("events", [])


def stop():
    """The agent is going: the voice and hearing workers go with it (their graphics memory free for the next run)."""
    for p in (_proc, _hproc):
        if p and p.poll() is None:
            p.kill()
            p.wait(timeout=5)
