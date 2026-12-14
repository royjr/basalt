"""Live voice's socket (GET /api/voice/ws, harness/ws.py): one connection that carries the microphone up and what was
heard down at the same time, in place of a request every 100 ms; the line duplex voice is built on.

Up:   binary frames: 16 kHz 16-bit mono PCM, any length
      text: {"type": "reset"} (what came before is not part of what follows: after a mute), {"type": "finish"} (the
      end: what is being said is heard now, not after a pause; answered with {"type": "finished"})
Down: text: {"type": "hello", "hearing": bool}, then each thing heard as it is: {"type": "start" | "partial" |
      "final" | "end", "text"?} (harness/stt_worker.py), {"type": "error", "message"} if the hearing fails."""
from __future__ import annotations

import base64
import json
import threading
import uuid

from harness import voice, ws


def serve(h):
    sock = ws.accept(h)
    if not sock:
        return
    sid = "ws-" + uuid.uuid4().hex[:12]
    lock = threading.Condition()
    st = {"pcm": bytearray(), "reset": True, "finish": False, "open": True}

    def say(obj):
        try:
            sock.send(json.dumps(obj))
        except (OSError, ws.Closed):
            with lock:
                st["open"] = False
                lock.notify()

    def hearing():                             # what came in since the last answer goes to the hearing in one piece
        while True:
            with lock:
                while st["open"] and not st["pcm"] and not st["finish"]:
                    lock.wait()
                if not st["open"]:
                    return
                pcm, reset, finish = bytes(st["pcm"]), st["reset"], st["finish"]
                st["pcm"].clear()
                st["reset"] = st["finish"] = False
            try:
                for e in voice.hear(sid, base64.b64encode(pcm).decode(), reset, finish):
                    say(e)
            except Exception as x:             # the worker went away: the page goes back to its own recognition
                say({"type": "error", "message": str(x)})
            if finish:
                say({"type": "finished"})

    say({"type": "hello", "hearing": voice.hearing_ready()})
    t = threading.Thread(target=hearing, daemon=True)
    t.start()
    try:
        while True:
            m = sock.recv()
            if m is None:
                break
            op, data = m
            with lock:
                if op == ws.BINARY:
                    if len(st["pcm"]) < 16000 * 2 * 30:   # 30 s behind: the hearing can't keep up; the rest is dropped
                        st["pcm"] += data
                else:
                    try:
                        msg = json.loads(data)
                    except ValueError:
                        continue
                    if msg.get("type") == "reset":
                        st["pcm"].clear()
                        st["reset"] = True
                    elif msg.get("type") == "finish":
                        st["finish"] = True
                lock.notify()
    except (OSError, ws.Closed):
        pass
    finally:
        with lock:
            st["open"] = False
            lock.notify()
        sock.close()
        try:
            voice.hear(sid, "", False, True)   # the stream is let go in the worker
        except Exception:
            pass
