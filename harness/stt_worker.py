"""Live voice's hearing: speech detection (Silero VAD) and transcription (Whisper large-v3-turbo, faster-whisper, on the
GPU), run by harness/voice.py in ~/.basalt/voice/.venv. The page streams the microphone (echo-cancelled by the browser,
16 kHz mono, 16-bit) in pieces of about 100 ms; each piece comes in as one JSON line and its events go out as one:

  in:  {"id": stream, "pcm": base64 of int16 samples, "reset": bool, "flush": bool}     or {"id": stream, "close": true}
       (flush: the stream ends here; what is being said is transcribed at once, not after a pause)
  out: {"ok": true, "events": [{"type": "start"} | {"type": "partial", "text": ...} | {"type": "final", "text": ...}
                               | {"type": "end"}]}

start: someone began talking (about 0.2 s of speech); partial: what they have said so far (every half second);
final: what they said, once they paused (about 0.6 s); end: the speech stopped but held no words."""
from __future__ import annotations

import base64
import json
import sys

import numpy as np

SR = 16000
FRAME = 512                      # Silero's window: 32 ms
START_FRAMES = 6                 # ~0.2 s of speech starts an utterance
END_FRAMES = 19                  # ~0.6 s of quiet ends it
PREROLL = int(0.35 * SR)         # kept from before the start, so the first syllable isn't cut
PARTIAL_EVERY = 0.5              # seconds of new speech between partials
MAX_UTT = 28 * SR
ON, OFF = 0.5, 0.35              # speech probability to count a frame as speech, and as quiet once talking
# the room: a frame only starts speech if it is also louder than the room's own sound (its floor, followed as it goes:
# down at once, up slowly, so a steady fan or hum sets it, not a voice) by a margin the sensitivity sets
FLOOR0, FLOOR_MIN, FLOOR_MAX = -60.0, -85.0, -25.0     # dBFS


def tuning(sens):
    """sensitivity 0..100 (or "auto", which is 50: the room's floor does the rest) -> (speech probability, dB over the floor)"""
    try:
        s = max(0.0, min(100.0, float(sens)))
    except (TypeError, ValueError):
        s = 50.0
    return 0.8 - 0.4 * s / 100, 20.0 - 16.0 * s / 100
JUNK = {"", "you", "thank you", "thank you.", "thanks for watching!", "thanks for watching.", "bye.", "bye", ".", "so",
        "thank you very much.", "okay.", "uh", "um", "hmm"}


def main():
    from faster_whisper import WhisperModel
    from faster_whisper.vad import get_vad_model
    from pathlib import Path
    whisper = WhisperModel(str(Path.home() / ".basalt/voice/models/whisper-turbo"), device="cuda", compute_type="float16")
    vad = get_vad_model().session
    whisper.transcribe(np.zeros(SR, np.float32), language="en", beam_size=1)   # the GPU's first run is the slow one
    streams: dict[str, dict] = {}

    def new():
        return {"audio": np.zeros(0, np.float32), "rest": np.zeros(0, np.float32), "h": np.zeros((1, 1, 128), np.float32),
                "c": np.zeros((1, 1, 128), np.float32), "ctx": np.zeros((1, 64), np.float32), "talking": False,
                "on": 0, "off": 0, "start": 0, "said": 0, "floor": None, "tune": tuning("auto"), "meter": False}

    def hear(audio: np.ndarray, langs=None) -> str:
        if langs:
            # only the languages the user speaks (Settings › Voice): Whisper scores them all, the best of these wins, and
            # the phrase is written in it
            _, _, probs = whisper.detect_language(audio)
            best = max((p for p in probs if p[0] in langs), key=lambda p: p[1], default=None)
            segs, _ = whisper.transcribe(audio, beam_size=1, vad_filter=False, condition_on_previous_text=False,
                                         language=best[0] if best else langs[0])
        else:
            # any language, and more than one in a sentence: each phrase is heard in its own (one language for the whole
            # utterance wrote the rest in it, or left it out)
            segs, _ = whisper.transcribe(audio, beam_size=1, vad_filter=False, condition_on_previous_text=False, multilingual=True)
        words = []
        for s in segs:
            if s.no_speech_prob > 0.6 and s.avg_logprob < -0.8:
                continue                                  # noise Whisper made words of
            words.append(s.text.strip())
        t = " ".join(words).strip()
        return "" if t.lower() in JUNK else t

    print(json.dumps({"ok": True, "ready": True}), flush=True)
    for line in sys.stdin:
        try:
            req = json.loads(line)
            sid = str(req.get("id") or "")
            if req.get("close"):
                streams.pop(sid, None)
                print(json.dumps({"ok": True, "events": []}), flush=True)
                continue
            if req.get("reset") or sid not in streams:
                streams[sid] = new()
            st = streams[sid]
            if "sens" in req:
                st["tune"] = tuning(req.get("sens"))
            if "meter" in req:
                st["meter"] = bool(req.get("meter"))
            if "langs" in req:
                st["langs"] = [x for x in req.get("langs") or [] if isinstance(x, str)][:8] or None
            pcm = np.frombuffer(base64.b64decode(req.get("pcm") or ""), np.int16).astype(np.float32) / 32768
            st["audio"] = np.concatenate([st["audio"], pcm])
            work = np.concatenate([st["rest"], pcm])
            n = len(work) // FRAME
            st["rest"] = work[n * FRAME:]
            events = []
            on_p, margin = st["tune"]
            top_db, top_p = -120.0, 0.0
            base = len(st["audio"]) - len(st["rest"]) - n * FRAME      # where these frames start in audio
            for i in range(n):
                fr = work[i * FRAME:(i + 1) * FRAME][None, :]
                x = np.concatenate([st["ctx"], fr], 1)
                out, st["h"], st["c"] = vad.run(None, {"input": x, "h": st["h"], "c": st["c"]})
                st["ctx"] = fr[:, -64:]
                p = float(out.reshape(-1)[0])
                at = base + (i + 1) * FRAME
                db = float(20 * np.log10(np.sqrt(np.mean(fr * fr)) + 1e-9))
                fl = st["floor"]
                if fl is None:
                    fl = min(max(db, FLOOR_MIN), FLOOR0)
                elif not st["talking"]:
                    fl += (db - fl) * (0.25 if db < fl else 0.008)
                st["floor"] = fl = min(max(fl, FLOOR_MIN), FLOOR_MAX)
                top_db, top_p = max(top_db, db), max(top_p, p)
                if not st["talking"]:
                    st["on"] = st["on"] + 1 if p > on_p and db > fl + margin else 0
                    if st["on"] >= START_FRAMES:
                        st.update(talking=True, off=0, start=max(0, at - START_FRAMES * FRAME - PREROLL), said=at)
                        events.append({"type": "start"})
                else:
                    st["off"] = st["off"] + 1 if p < OFF else 0
                    if st["off"] >= END_FRAMES or at - st["start"] > MAX_UTT:
                        text = hear(st["audio"][st["start"]:at], st.get("langs"))
                        events.append({"type": "final", "text": text} if text else {"type": "end"})
                        st.update(talking=False, on=0, off=0)
            if st["meter"] and n:                       # the test meter (Settings › Voice): how loud, the room, the line
                fl = st["floor"] if st["floor"] is not None else FLOOR0
                events.insert(0, {"type": "level", "db": round(top_db, 1), "floor": round(fl, 1), "gate": round(fl + margin, 1),
                                  "p": round(top_p, 2), "talking": st["talking"]})
            if st["talking"] and len(st["audio"]) - st["said"] >= PARTIAL_EVERY * SR:
                st["said"] = len(st["audio"])
                text = hear(st["audio"][st["start"]:], st.get("langs"))
                if text:
                    events.append({"type": "partial", "text": text})
            if not st["talking"] and len(st["audio"]) > 2 * PREROLL:       # idle: keep only what a start could need
                drop = len(st["audio"]) - PREROLL
                st["audio"] = st["audio"][drop:]
            elif st["talking"] and st["start"] > 0:                         # talking: from the utterance's start on
                st["audio"] = st["audio"][st["start"]:]
                st["said"] -= st["start"]; st["start"] = 0
            if req.get("flush") and st["talking"]:                          # stopped mid-sentence: what was said, now
                text = hear(st["audio"][st["start"]:], st.get("langs"))
                events.append({"type": "final", "text": text} if text else {"type": "end"})
                st.update(talking=False, on=0, off=0)
            if req.get("flush"):
                streams.pop(sid, None)
            print(json.dumps({"ok": True, "events": events}), flush=True)
        except Exception as e:                                             # one bad piece never ends the worker
            print(json.dumps({"ok": False, "error": str(e)[:300], "events": []}), flush=True)


if __name__ == "__main__":
    main()
