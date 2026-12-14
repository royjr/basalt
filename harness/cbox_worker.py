"""Chatterbox Multilingual (Resemble AI, MIT): live voice's expressive voice, in 23 languages, streamed. Run by its own
environment's Python (~/.basalt/voice/chatterbox/.venv: PyTorch and chatterbox-tts), never the agent's; harness/voice.py
starts it and keeps it.

Streamed: Chatterbox makes a sentence's speech tokens one by one (T3), then turns them into sound (S3Gen). Here the sound
is made as the tokens come: every few tokens all of them so far are turned into sound again and only the new part is
sent; its last 150 ms, which the next tokens can still change, is held back, and each join is blended so it can't
be heard. The first sound is out after
the first few tokens, not the whole sentence.

In:  one request a line on stdin: {"id", "text", "lang", "ex"} (ex: how much feeling, 0.25 flat to 1.0 strong), or
     {"cancel": id} (stop that one now)
Out: per request, lines {"id", "pcm": N} each followed by N bytes of 16-bit mono PCM at 24 kHz, then {"id", "done": true}
     (or {"id", "error": "..."}); first a line {"ready": true, "sr": 24000}"""
from __future__ import annotations

import json
import os
import queue
import sys
import threading

HOME = os.path.expanduser("~/.basalt/voice/chatterbox/models")
# which speech model: "v3" (Multilingual V3: more natural, steadier, needs no alignment checker) if its weights are here,
# unless CBOX_MODEL says "v2"
V3 = os.environ.get("CBOX_MODEL", "v3") != "v2" and os.path.exists(os.path.join(HOME, "t3_mtl23ls_v3.safetensors"))
VOICES = os.path.expanduser("~/.basalt/voice/chatterbox/voices")   # <voice>/base.wav and <voice>/<mood>.wav
FIRST, EVERY = 14, 24                     # tokens before the first piece (25 a second), then per piece
LOOK, HOLD = 3600, 960                    # the last 150 ms can still change with the next tokens: not sent yet; 40 ms blended


def main():
    import numpy as np
    import torch
    import torch.nn.functional as F
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS, SUPPORTED_LANGUAGES, punc_norm
    from chatterbox.models.t3.modules.cond_enc import T3Cond
    from chatterbox.mtl_tts import Conditionals
    from transformers.generation.logits_process import MinPLogitsWarper, RepetitionPenaltyLogitsProcessor, TopPLogitsWarper

    out = sys.stdout.buffer
    # its speech model in bfloat16 (2.3 GB at most in all, not 3.4: the graphics card is shared with Basalt's model,
    # which grows as it works, and with the hearing)
    if V3:                                       # the same model, other weights: the installed code asks for V2's by name
        import chatterbox.mtl_tts as mt
        load = mt.load_safetensors
        mt.load_safetensors = lambda f, *a, **k: load(str(f).replace("t3_mtl23ls_v2", "t3_mtl23ls_v3"), *a, **k)
    m = ChatterboxMultilingualTTS.from_local(HOME, device="cpu")
    m.t3 = m.t3.to("cuda", dtype=torch.bfloat16)
    m.s3gen, m.ve, m.device = m.s3gen.to("cuda"), m.ve.to("cuda"), "cuda"
    m.conds = m.conds.to("cuda")
    for k in ("speaker_emb", "cond_prompt_speech_emb", "emotion_adv"):
        v = getattr(m.conds.t3, k, None)
        if v is not None and torch.is_floating_point(v):
            setattr(m.conds.t3, k, v.to(torch.bfloat16))
    t3, gen = m.t3, m.s3gen
    builtin = m.conds
    made: dict = {}

    def conds(voice: str, mood: str):
        """The voice to speak in: VOICES/<voice>/<mood>.wav (that voice saying a line in that mood: its delivery carries
        over), else its base.wav, else the built-in voice. Each is prepared once, kept on disk beside its clip."""
        voice = "".join(ch for ch in str(voice or "") if ch.isalnum() or ch in "_-")
        mood = "".join(ch for ch in str(mood or "") if ch.isalpha())
        for name in ([mood] if mood else []) + ["base"]:
            if not voice:
                break
            wav = os.path.join(VOICES, voice, name + ".wav")
            if not os.path.exists(wav):
                continue
            key = (voice, name)
            if key not in made:
                pt = wav[:-4] + ".pt"
                if os.path.exists(pt) and os.path.getmtime(pt) >= os.path.getmtime(wav):
                    c = Conditionals.load(pt, map_location="cpu").to("cuda")
                else:
                    m.prepare_conditionals(wav, exaggeration=0.5)
                    c = m.conds
                    c.save(pt)
                for k in ("speaker_emb", "cond_prompt_speech_emb", "emotion_adv"):
                    v = getattr(c.t3, k, None)
                    if v is not None and torch.is_floating_point(v):
                        setattr(c.t3, k, v.to(torch.bfloat16))
                made[key] = c
            return made[key]
        return builtin
    cancelled: set = set()
    jobs: queue.Queue = queue.Queue()

    def reader():
        for line in sys.stdin:
            try:
                req = json.loads(line)
            except ValueError:
                continue
            if "cancel" in req:
                cancelled.add(req["cancel"])
            else:
                jobs.put(req)
        jobs.put(None)

    def send(head: dict, data: bytes = b""):
        out.write(json.dumps(head).encode() + b"\n" + data)
        out.flush()

    def tokens(text: str, lang: str, ex: float, rid):
        """Speech tokens as T3 makes them (its own loop, as a generator)."""
        if abs(float(ex) - float(m.conds.t3.emotion_adv[0, 0, 0].item())) > 0.01:
            c = m.conds.t3
            m.conds.t3 = T3Cond(speaker_emb=c.speaker_emb, cond_prompt_speech_tokens=c.cond_prompt_speech_tokens,
                                emotion_adv=ex * torch.ones(1, 1, 1)).to(device=m.device)
            m.conds.t3.emotion_adv = m.conds.t3.emotion_adv.to(torch.bfloat16)
        tt = m.tokenizer.text_to_tokens(punc_norm(text), language_id=lang).to(m.device)
        tt = torch.cat([tt, tt], dim=0)
        tt = F.pad(F.pad(tt, (1, 0), value=t3.hp.start_text_token), (0, 1), value=t3.hp.stop_text_token)
        from chatterbox.models.t3.inference.alignment_stream_analyzer import AlignmentStreamAnalyzer
        from chatterbox.models.t3.inference.t3_hf_backend import T3HuggingfaceBackend
        bos = t3.hp.start_speech_token * torch.ones_like(tt[:, :1])
        embeds, len_cond = t3.prepare_input_embeds(t3_cond=m.conds.t3, text_tokens=tt, speech_tokens=bos, cfg_weight=0.5)
        asa = None if V3 else AlignmentStreamAnalyzer(t3.tfmr, None, text_tokens_slice=(len_cond, len_cond + tt.size(-1)),
                                                      alignment_layer_idx=9, eos_idx=t3.hp.stop_speech_token)
        pm = T3HuggingfaceBackend(config=t3.cfg, llama=t3.tfmr, speech_enc=t3.speech_emb, speech_head=t3.speech_head,
                                  alignment_stream_analyzer=asa)
        b = torch.tensor([[t3.hp.start_speech_token]], dtype=torch.long, device=m.device)
        be = t3.speech_emb(b) + t3.speech_pos_emb.get_fixed_embedding(0)
        o = pm(inputs_embeds=torch.cat([embeds, torch.cat([be, be])], dim=1), past_key_values=None, use_cache=True,
               output_attentions=not V3, output_hidden_states=True, return_dict=True)
        past, ids = o.past_key_values, b.clone()
        minp, topp, rep = MinPLogitsWarper(min_p=0.05), TopPLogitsWarper(top_p=1.0), RepetitionPenaltyLogitsProcessor(penalty=1.2 if V3 else 2.0)   # V3's own setting; at V2's 2.0 it rarely ends a line, breathing on to the cap
        # Chatterbox runs on past the end of a short line about half the time, inventing words: no line is allowed much
        # longer than its text could take to say (25 tokens a second; 12 characters a second is slow speech)
        cap = int(25 * (0.6 + len(text) / 12))
        for i in range(min(1000, cap)):
            if rid in cancelled:
                return
            lg = o.logits[:, -1, :].float()
            lg = lg[0:1] + 0.5 * (lg[0:1] - lg[1:2])
            if asa:
                lg = asa.step(lg, next_token=ids[0, -1].item())
            lg = rep(ids[:1], lg) / 0.8
            lg = topp(ids[:1], minp(ids[:1], lg))
            nt = torch.multinomial(torch.softmax(lg, dim=-1), num_samples=1)
            if nt.view(-1) == t3.hp.stop_speech_token:
                return
            ids = torch.cat([ids, nt], dim=1)
            yield int(nt)
            e = t3.speech_emb(nt) + t3.speech_pos_emb.get_fixed_embedding(i + 1)
            o = pm(inputs_embeds=torch.cat([e, e]), past_key_values=past, output_attentions=not V3,
                   output_hidden_states=True, return_dict=True)
            past = o.past_key_values

    def sound(toks: list, final: bool):
        from chatterbox.models.s3tokenizer import drop_invalid_tokens
        st = drop_invalid_tokens(torch.tensor(toks, device=m.device)).to(m.device)
        if st.numel() < 4:
            return np.zeros(0, np.float32)
        mels = gen.flow_inference(st, ref_dict=m.conds.gen, finalize=True).to(dtype=gen.dtype)   # its unfinished mode fails here
        wav, _ = gen.hift_inference(mels, None)
        wav = wav.squeeze(0)
        k = min(len(wav), len(gen.trim_fade))
        wav[:k] *= gen.trim_fade[:k]                  # its fade-in, against spill from the reference voice
        return wav.float().cpu().numpy()

    def speak(req):
        rid, text = req.get("id"), " ".join(str(req.get("text") or "").split())[:1500]
        lang = (req.get("lang") or "en").lower()
        lang = lang if lang in SUPPORTED_LANGUAGES else "en"
        ex = min(1.5, max(0.0, float(req.get("ex") or 0.5)))
        if not text:
            return send({"id": rid, "done": True})
        m.conds = conds(req.get("voice"), req.get("mood"))
        toks, sent, tail, nxt = [], 0, None, FIRST
        with torch.inference_mode():
            for t in tokens(text, lang, ex, rid):
                toks.append(t)
                if len(toks) >= nxt:
                    nxt = len(toks) + EVERY
                    w = sound(toks, False)
                    sent, tail = emit(rid, w, sent, tail, False)
            if rid in cancelled:
                cancelled.discard(rid)
                return send({"id": rid, "done": True, "cancelled": True})
            w = sound(toks, True)
            if len(toks) >= int(25 * (0.6 + len(text) / 12)) and len(w) > 4800:   # cut at the cap: faded, not clipped
                w[-4800:] *= np.linspace(1, 0, 4800, dtype=np.float32)
            elif V3 and len(w) > sent + 960:     # ended by itself: its last token, made with failing attention, is ~40 ms of noise
                w = w[:-960]
            emit(rid, w, sent, tail, True)
        send({"id": rid, "done": True})

    fade = None

    def emit(rid, w, sent, tail, final):
        """The new part of the sound since `sent`, all of it if final, else all but the last HOLD samples; the held back
        bit of the last piece blended into this one's start."""
        nonlocal fade
        end = len(w) if final else max(sent, len(w) - LOOK)
        if end <= sent:
            return sent, tail
        piece = w[sent:end].copy()
        if tail is not None and len(piece) >= len(tail):
            if fade is None or len(fade) != len(tail):
                fade = np.linspace(0, 1, len(tail), dtype=np.float32)
            piece[:len(tail)] = tail * (1 - fade) + piece[:len(tail)] * fade
        nt = None if final else w[end:end + HOLD].copy()
        pcm = (np.clip(piece, -1, 1) * 32767).astype(np.int16).tobytes()
        send({"id": rid, "pcm": len(pcm)}, pcm)
        return end, nt

    threading.Thread(target=reader, daemon=True).start()
    with torch.inference_mode():                       # the first run is the slow one: done before any request
        for t, l in (("Ready when you are. This warms everything up, so the first real reply starts at once.", "en"), ("جاهز.", "ar")):
            toks = list(tokens(t, l, 0.5, None))
            for n in range(FIRST, len(toks) + EVERY, EVERY):
                sound(toks[:n], True)
    send({"ready": True, "sr": m.sr})
    while True:
        req = jobs.get()
        if req is None:
            return
        try:
            speak(req)
        except Exception as e:
            import traceback; traceback.print_exc(file=sys.stderr)
            send({"id": req.get("id"), "error": f"{type(e).__name__}: {e}"})


if __name__ == "__main__":
    main()
