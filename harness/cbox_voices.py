"""Makes Chatterbox's voices (harness/cbox_worker.py reads them), with nothing downloaded: each is one of Kokoro's voices
(Apache-2.0, already here) reading a short passage, which Chatterbox then speaks like in every language; and for each
mood, that voice saying a line in that mood, so a mood tag changes how it sounds, not only how strongly.

    python -m harness.cbox_voices            # the agent must be running, its expressive voice up

Writes ~/.basalt/voice/chatterbox/voices/<name>/base.wav and <mood>.wav. Run again to remake them.
"""
from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

API = "http://127.0.0.1:8081/api/tts"
OUT = Path.home() / ".basalt/voice/chatterbox/voices"
# name: the Kokoro voice it starts from
VOICES = {"heart": "af_heart", "bella": "af_bella", "michael": "am_michael", "fenrir": "am_fenrir",
          "emma": "bf_emma", "george": "bm_george"}
BASE = ("I keep a small notebook by the window, and every morning I write down one thing I noticed the day before. "
        "Most of it is ordinary, but now and then a line surprises me.")
# each mood: a line that carries it, and how strongly Chatterbox plays it (the page's MOODS)
MOODS = {
    "calm": ("Take your time. There's no rush at all; we'll go through it slowly, one step after another.", .3),
    "gentle": ("Hey, it's alright. You did your best, and that's more than enough for today.", .35),
    "serious": ("Listen carefully. This part matters, and if we get it wrong, everything after it fails.", .35),
    "sad": ("I really thought it would work out this time. I'm sorry. I know how much it meant to you.", .45),
    "warm": ("It's so good to hear from you. I was just thinking about you this morning, actually.", .5),
    "happy": ("Oh, that's wonderful news! I'm really glad it worked out the way you hoped.", .7),
    "playful": ("Oh, you think you can beat me at this? Go on then, show me what you've got!", .75),
    "excited": ("No way! You actually did it? That's amazing, I can't believe it, congratulations!", .95),
}


def say(body: dict) -> bytes:
    req = urllib.request.Request(API, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def main():
    for _ in range(120):                           # its expressive voice up first: the mood lines are its own
        r = json.loads(urllib.request.urlopen(urllib.request.Request(
            API + "/warm", b'{"engine":"cbox"}', {"Content-Type": "application/json"}), timeout=30).read())
        if r.get("expressive"):
            break
        time.sleep(2)
    else:
        raise SystemExit("the expressive voice did not start")
    for name, kokoro in VOICES.items():
        d = OUT / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "base.wav").write_bytes(say({"text": BASE, "voice": kokoro, "speed": 1.0}))
        for p in d.glob("*.pt"):                     # its prepared copies are of the old clips
            p.unlink()
        for mood, (line, ex) in MOODS.items():
            (d / f"{mood}.wav").write_bytes(say({"text": line, "engine": "cbox", "lang": "en", "ex": ex, "voice": name}))
        print(name, "done", flush=True)


if __name__ == "__main__":
    main()
