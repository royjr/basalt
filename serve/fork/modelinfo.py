"""What a .basalt file says about itself, read from its header without loading any weights (FORK.md).

info(path) gives a summary (name, family, shape, quantization, abilities, sampling defaults) and `header`: every
metadata field, with the long tables (tokenizer vocabularies, per-tensor records, source shards) cut to a count.
`python -m serve.fork.modelinfo FILE` prints the summary for the terminal."""
from __future__ import annotations

import json
import os
import sys
from collections import Counter

from serve.engine.modelfile import ModelFile, sampling_defaults

_cache: dict[tuple, dict] = {}
LONG = 400      # a field whose JSON is longer than this is shown as its length


def _short(v):
    """A value with its long lists and dicts cut to a note of their size."""
    if isinstance(v, dict):
        return {k: _short(x) for k, x in v.items()}
    if isinstance(v, list) and len(json.dumps(v)) > LONG:
        return f"[{len(v)} items]"
    if isinstance(v, str) and len(v) > LONG:
        return v[:LONG] + "…"
    return v


def info(path: str) -> dict:
    """Never raises for a file that exists: whatever a header holds (older or newer layouts, odd types, a damaged
    meta section), the summary has every key, with None where the header does not say, and `note` says what could not
    be read."""
    st = os.stat(path)
    key = (os.path.realpath(path), st.st_size, st.st_mtime_ns)
    if key not in _cache:
        try:
            _cache[key] = _read(path, st.st_size)
        except Exception as e:                       # a layout nobody foresaw: the parts that do read, and why
            _cache[key] = _fallback(path, st.st_size, e)
    return _cache[key]


EMPTY = {"name": None, "base_model": None, "base_org": None, "base_url": None, "architecture": None, "license": None,
         "tags": None, "file_bytes": 0, "layers": None, "context_length": None, "embedding": None, "heads": None,
         "kv_heads": None, "experts": None, "experts_used": None, "expert_ff": None, "vocab": None,
         "quant": {"experts": None, "dense": None, "tensor_types": {}}, "abilities": [], "sampling": {}, "format": None,
         "converter": None, "checkpoint": None, "source_files": 0, "tensors": 0, "sections": {}, "note": None}


def _fallback(path: str, size: int, e: Exception) -> dict:
    s = json.loads(json.dumps(EMPTY))
    s.update(name=os.path.basename(path).removesuffix(".basalt"), file_bytes=size,
             note=f"part of this header could not be read ({type(e).__name__}: {e})")
    header: dict = {}
    try:
        mf = ModelFile(path)
        s["sections"] = {n: v[1] for n, v in mf.sections.items()}
        meta = json.loads(mf.read("meta"))
        header = {k: _short(v) for k, v in meta.items()} if isinstance(meta, dict) else {"meta": _short(meta)}
        if isinstance(meta, dict) and isinstance(meta.get("name"), str):
            s["name"] = meta["name"]
    except Exception as e2:
        header = {"error": f"{type(e2).__name__}: {e2}"}
    return {"summary": s, "header": header}


def _dict(x) -> dict:
    return x if isinstance(x, dict) else {}


def _num(x):
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return x
    if isinstance(x, list) and x and all(isinstance(v, (int, float)) for v in x):
        return max(x)                                # per-layer values: the largest
    if isinstance(x, str) and x.strip().isdigit():
        return int(x)
    return None


def _text(x):
    """A header value that is a sentence, or an object naming one, as its first clause."""
    if isinstance(x, dict):
        x = next((x[k] for k in ("format", "projections", "name", "type", "tool") if isinstance(x.get(k), str)), None)
    if isinstance(x, list):
        x = ", ".join(str(v) for v in x[:6] if isinstance(v, (str, int, float)))
    if not isinstance(x, str) or not x.strip():
        return None
    return x.split(":")[0].split(" with ")[0].split(", ")[0].strip()[:120]


def _read(path: str, size: int) -> dict:
    mf = ModelFile(path)
    sections = {name: s[1] for name, s in mf.sections.items()}
    meta = _dict(json.loads(mf.read("meta")) if "meta" in mf.sections else {})
    kv = _dict(meta.get("gguf_kv"))
    arch = _text(kv.get("general.architecture")) or _text(meta.get("arch")) or _text(meta.get("architecture")) or ""
    hf = _dict(meta.get("hf_config"))
    tc = _dict(hf.get("text_config")) or hf
    hf_keys = {"block_count": ("num_hidden_layers", "n_layer", "num_layers"),
               "context_length": ("max_position_embeddings", "max_sequence_length", "n_positions", "seq_length"),
               "embedding_length": ("hidden_size", "n_embd", "d_model"),
               "attention.head_count": ("num_attention_heads", "n_head"),
               "attention.head_count_kv": ("num_key_value_heads",),
               "expert_count": ("num_experts", "num_local_experts", "n_routed_experts"),
               "expert_used_count": ("num_experts_per_tok", "top_k_experts", "moe_top_k"),
               "expert_feed_forward_length": ("moe_intermediate_size",)}

    def a(k):          # a shape value: from the GGUF keys, else the Hugging Face config the file carries
        v = _num(kv.get(f"{arch}.{k}"))
        for n in hf_keys.get(k, ()):
            if v is None:
                v = _num(tc.get(n))
        return v
    ckpt = _dict(meta.get("checkpoint"))
    tensors = meta.get("tensors")
    trecs = tensors.values() if isinstance(tensors, dict) else tensors if isinstance(tensors, list) else []
    by_type = Counter()
    for t in trecs:
        if isinstance(t, dict):
            by_type[str(t.get("type", "?"))] += _num(t.get("bytes")) or 0

    def under(*prefixes):
        return sum(v for n, v in sections.items() if n.startswith(prefixes)) or None
    abilities = []
    vis = _dict(meta.get("vision"))
    if meta.get("vision") or "vision/mmproj" in sections:
        abilities.append({"name": "vision", "note": "images in prompts",
                          "bytes": _num(vis.get("mmproj_bytes")) or sections.get("vision/mmproj")})
    if meta.get("mtp") or under("mtp/"):
        abilities.append({"name": "MTP drafter", "note": "multi-token prediction speeds up generation", "bytes": under("mtp/")})
    if meta.get("assistant"):
        src = _text(_dict(meta.get("assistant")).get("source")) or "assistant"
        abilities.append({"name": "Assistant drafter", "note": f"a small {src} model drafts tokens for speed",
                          "bytes": under("assistant", "draft")})
    if meta.get("dflash2"):
        df = _dict(meta.get("dflash2"))
        abilities.append({"name": "DFlash 2 drafter",
                          "note": f"{df.get('layers')} layers, blocks of {df.get('block')}" if df else "speculative drafter",
                          "bytes": _num(df.get("bytes"))})
    for k, label, note in (("dense_i8", "int8 dense layers", "faster dense matmuls"),
                           ("head_i8", "int8 output head", "faster vocabulary projection"),
                           ("hc_fp8", "FP8 hyper-connections", None), ("hc8", "8-bit hyper-connections", None)):
        if meta.get(k) or k in sections:
            abilities.append({"name": label, "note": note, "bytes": _num(_dict(meta.get(k)).get("bytes")) or sections.get(k)})
    known = {"name", "arch", "architecture", "gguf_kv", "tensors", "hf_config", "checkpoint", "converter", "sources",
             "license", "format", "version", "vision", "mtp", "assistant", "dflash2", "dense_i8", "head_i8", "hc_fp8", "hc8"}
    for k, v in meta.items():                        # flags this reader does not know yet still show
        if k not in known and v is True:
            abilities.append({"name": k.replace("_", " "), "note": "named in the header", "bytes": None})
    vocab = kv.get("tokenizer.ggml.tokens")
    try:
        sampling = sampling_defaults(meta)
    except Exception:
        sampling = {}
    moe = a("expert_count") or tc.get("enable_moe_block") is True
    fmt = _text(meta.get("format"))
    summary = {
        **EMPTY,
        "name": _text(meta.get("name")) or _text(kv.get("general.name")) or os.path.basename(path).removesuffix(".basalt"),
        "base_model": _text(kv.get("general.base_model.0.name")),
        "base_org": _text(kv.get("general.base_model.0.organization")),
        "base_url": kv.get("general.base_model.0.repo_url") if isinstance(kv.get("general.base_model.0.repo_url"), str) else None,
        "architecture": arch or None,
        "license": _text(kv.get("general.license")) or _text(meta.get("license")),
        "tags": kv.get("general.tags") if isinstance(kv.get("general.tags"), list) else None,
        "file_bytes": size,
        "layers": a("block_count"), "context_length": a("context_length"), "embedding": a("embedding_length"),
        "heads": a("attention.head_count"), "kv_heads": a("attention.head_count_kv"),
        "experts": a("expert_count"), "experts_used": a("expert_used_count"), "expert_ff": a("expert_feed_forward_length"),
        "vocab": len(vocab) if isinstance(vocab, list) else _num(tc.get("vocab_size")),
        "quant": {"experts": _text(ckpt.get("experts")) if moe or not hf else None,
                  "dense": _text(ckpt.get("dense")) or _text(ckpt.get("projections")),
                  "tensor_types": dict(by_type.most_common())},
        "abilities": abilities,
        "sampling": sampling if isinstance(sampling, dict) else {},
        "format": f"{fmt} v{meta.get('version')}" if fmt else None,
        "converter": _text(_dict(meta.get("converter")).get("tool")),
        "checkpoint": _text(ckpt.get("dir")),
        "source_files": len(meta["sources"]) if isinstance(meta.get("sources"), list) else 0,
        "tensors": len(trecs) if hasattr(trecs, "__len__") else 0,
        "sections": sections,
    }
    header = {k: _short(v) for k, v in meta.items() if k not in ("gguf_kv", "tensors")}
    header["tensors"] = f"[{summary['tensors']} tensors]"
    header["gguf_kv"] = {k: _short(v) for k, v in sorted(kv.items())}
    return {"summary": summary, "header": header}


def _gb(n):
    return f"{(n or 0) / 1e9:.1f} GB"


def describe(path: str) -> str:
    s = info(path)["summary"]
    rows = [("name", s["name"]),
            ("based on", " · ".join(x for x in (s["base_model"], s["base_org"]) if x)),
            ("family", f"{s['architecture']}  ·  licence {s['license']}"),
            ("shape", " · ".join(x for x in (
                s["layers"] and f"{s['layers']} layers",
                s["experts"] and f"{s['experts']} experts, {s['experts_used']} active",
                s["embedding"] and f"width {s['embedding']}",
                s["vocab"] and f"vocab {s['vocab']:,}") if x)),
            ("context", s["context_length"] and f"{s['context_length']:,} tokens max"),
            ("quant", " · ".join(x for x in (s["quant"]["experts"] and f"experts {s['quant']['experts']}",
                                             s["quant"]["dense"] and f"dense {s['quant']['dense']}") if x)),
            ("abilities", ", ".join(a["name"] + (f" ({_gb(a['bytes'])})" if a.get("bytes") else "") for a in s["abilities"])),
            ("sampling", ", ".join(f"{k} {v}" for k, v in s["sampling"].items())),
            ("file", f"{_gb(s['file_bytes'])} · {s['format']} · converted from {s['source_files']} source files")]
    return "\n".join(f"  {k:<10} {v}" for k, v in rows if v)


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(describe(p))
