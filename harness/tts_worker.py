"""Kokoro text-to-speech, for live voice (harness/voice.py starts it): run by the voice environment's Python
(~/.basalt/voice/.venv, with kokoro-onnx), never the agent's, so the agent needs none of its packages.

One request a line on stdin, {"text", "voice", "speed"}; each answer is a line {"ok": true, "bytes": N} followed by N
bytes of a 16-bit mono WAV, or a line {"ok": false, "error": "..."}. The model loads once, at start."""
import io
import json
import os
import sys
import wave

import numpy as np
from kokoro_onnx import Kokoro

HOME = os.path.expanduser("~/.basalt/voice/models")


def main():
    k = Kokoro(f"{HOME}/model.onnx", f"{HOME}/voices.bin")
    k.create("Ready.", voice="af_heart", lang="en-us")           # the first run is the slow one: done before any request
    out = sys.stdout.buffer
    out.write(b'{"ok": true, "ready": true}\n'); out.flush()
    for line in sys.stdin:
        try:
            req = json.loads(line)
            v = req.get("voice") or "af_heart"
            audio, sr = k.create(str(req["text"])[:2000], voice=v, speed=float(req.get("speed") or 1.0),
                                 lang="en-gb" if v.startswith("b") else "en-us")   # the British voices, said the British way
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
                w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
            data = buf.getvalue()
            out.write(json.dumps({"ok": True, "bytes": len(data)}).encode() + b"\n" + data)
        except Exception as e:                      # one bad request never ends the worker
            out.write(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}).encode() + b"\n")
        out.flush()


if __name__ == "__main__":
    main()
