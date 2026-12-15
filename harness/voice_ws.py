"""Live voice's socket (GET /api/voice/ws, harness/ws.py): one connection that carries the microphone up and what was
heard down at the same time, in place of a request every 100 ms; the line duplex voice is built on.

Up:   binary frames: 16 kHz 16-bit mono PCM, any length
      text: {"type": "reset"} (what came before is not part of what follows: after a mute), {"type": "finish"} (the
      end: what is being said is heard now, not after a pause; answered with {"type": "finished"})
      {"type": "say", "id", "text", "lang", "ex", "voice", "mood"}: say this line in the expressive voice (harness/cbox.py), after any
      before it; {"type": "hush"}: drop what's waiting and stop the line being said
Down: text: {"type": "hello", "hearing": bool, "speak": bool}, then each thing heard as it is: {"type": "start" |
      "partial" | "final" | "end", "text"?} (harness/stt_worker.py), {"type": "error", "message"} if the hearing fails;
      {"type": "speak_ready"} once the expressive voice is up (it starts with the socket, in about ten seconds);
      per line: {"type": "say_start", "id"}, its sound as binary frames (16-bit mono PCM, 24 kHz) as it's made, then
      {"type": "say_end", "id", "ok"} (not ok: it couldn't, and the page says it with its other voice)."""
from __future__ import annotations

import base64
import json
import threading
import uuid

import queue
import re
import urllib.parse

from harness import cbox, voice, ws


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
                for e in voice.hear(sid, base64.b64encode(pcm).decode(), reset, finish, langs if reset else None, opts if reset else None):
                    say(e)
            except Exception as x:             # the worker went away: the page goes back to its own recognition
                say({"type": "error", "message": str(x)})
            if finish:
                say({"type": "finished"})

    lines: queue.Queue = queue.Queue()
    now = {"id": None}

    def speaking():                            # the lines, one after another, each streamed as it's made
        while st["open"]:
            item = lines.get()
            if item is None:
                return
            rid = str(item.get("id"))
            now["id"] = rid
            say({"type": "say_start", "id": rid})

            def piece(b):
                try:
                    sock.send(b, ws.BINARY)
                except (OSError, ws.Closed):
                    cbox.cancel(rid)
            try:                                # a bad number from the page: the default, not a dead speaker
                ex = min(max(float(item.get("ex") or 0.5), 0.0), 2.0)
            except (TypeError, ValueError):
                ex = 0.5
            ok = cbox.speak(rid, str(item.get("text") or ""), str(item.get("lang") or "en"), ex, piece,
                            str(item.get("voice") or ""), str(item.get("mood") or ""))
            now["id"] = None
            say({"type": "say_end", "id": rid, "ok": ok})

    def up():                                  # tell the page once the expressive voice can speak
        import time
        for _ in range(90):
            if not st["open"] or cbox.ready():
                break
            time.sleep(1)
        if st["open"] and cbox.ready():
            say({"type": "speak_ready"})

    q = urllib.parse.parse_qs(h.path.partition("?")[2] or "")
    # the languages the user speaks (Settings › Voice): each phrase is heard as one of them; none given, any language
    langs = [x for x in (q.get("langs", [""])[0]).split(",") if re.fullmatch(r"[a-z]{2,3}", x)][:8]
    # the mic's sensitivity (Settings › Voice: "auto" or 0..100) and, for the test there, a level reading per piece
    sens = (q.get("sens", ["auto"])[0])[:4]
    opts = {"sens": sens if re.fullmatch(r"auto|\d{1,3}", sens) else "auto", "meter": q.get("meter", [""])[0] == "1"}
    talk = "speak=1" in (h.path.partition("?")[2] or "")   # live voice (?speak=1) starts the expressive voice; dictation doesn't
    if talk:
        cbox.warm()
    say({"type": "hello", "hearing": voice.hearing_ready(), "speak": talk and cbox.ready()})
    t = threading.Thread(target=hearing, daemon=True)
    t.start()
    threading.Thread(target=speaking, daemon=True).start()
    if talk and cbox.available() and not cbox.ready():
        threading.Thread(target=up, daemon=True).start()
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
                    if msg.get("type") == "say":
                        if lines.qsize() < 64:      # far ahead of the speaker: the page is looping; the rest is dropped
                            lines.put(msg)
                        else:
                            say({"type": "say_end", "id": str(msg.get("id")), "ok": False})
                    elif msg.get("type") == "hush":
                        while not lines.empty():
                            try:
                                lines.get_nowait()
                            except queue.Empty:
                                break
                        if now["id"]:
                            cbox.cancel(now["id"])
                    elif msg.get("type") == "reset":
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
        lines.put(None)
        if now["id"]:
            cbox.cancel(now["id"])
        sock.close()
        try:
            voice.hear(sid, "", False, True)   # the stream is let go in the worker
        except Exception:
            pass
