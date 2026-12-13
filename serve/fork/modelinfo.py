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
    st = os.stat(path)
    key = (os.path.realpath(path), st.st_size, st.st_mtime_ns)
    if key not in _cache:
        _cache[key] = _read(path, st.st_size)
    return _cache[key]


def _read(path: str, size: int) -> dict:
    mf = ModelFile(path)
    meta = json.loads(mf.read("meta"))
    kv = meta.get("gguf_kv") or {}
    arch = kv.get("general.architecture") or ""
    a = lambda k: kv.get(f"{arch}.{k}")
    ckpt = meta.get("checkpoint") or {}
    tensors = meta.get("tensors") or {}
    by_type = Counter()
    for t in tensors.values():
        by_type[t.get("type", "?")] += t.get("bytes", 0)
    sections = {name: s[1] for name, s in mf.sections.items()}
    abilities = []
    if meta.get("vision") or "vision/mmproj" in sections:
        abilities.append({"name": "vision", "note": "images in prompts",
                          "bytes": (meta.get("vision") or {}).get("mmproj_bytes") or sections.get("vision/mmproj")})
    if meta.get("mtp") or any(n.startswith("mtp/") for n in sections):
        abilities.append({"name": "MTP drafter", "note": "multi-token prediction speeds up generation",
                          "bytes": sum(v for n, v in sections.items() if n.startswith("mtp/"))})
    if meta.get("dflash2"):
        d = meta["dflash2"]
        abilities.append({"name": "DFlash 2 drafter", "note": f"{d.get('layers')} layers, blocks of {d.get('block')}",
                          "bytes": d.get("bytes")})
    for k, label, note in (("dense_i8", "int8 dense layers", "faster dense matmuls"),
                           ("head_i8", "int8 output head", "faster vocabulary projection"),
                           ("hc_fp8", "FP8 hyper-connections", None), ("hc8", "8-bit hyper-connections", None)):
        if meta.get(k) or k in sections:
            m = meta.get(k) if isinstance(meta.get(k), dict) else {}
            abilities.append({"name": label, "note": note, "bytes": m.get("bytes") or sections.get(k)})
    summary = {
        "name": meta.get("name") or kv.get("general.name"),
        "base_model": kv.get("general.base_model.0.name"),
        "base_org": kv.get("general.base_model.0.organization"),
        "base_url": kv.get("general.base_model.0.repo_url"),
        "architecture": arch,
        "license": kv.get("general.license") or meta.get("license"),
        "tags": kv.get("general.tags"),
        "file_bytes": size,
        "layers": a("block_count"),
        "context_length": a("context_length"),
        "embedding": a("embedding_length"),
        "heads": a("attention.head_count"), "kv_heads": a("attention.head_count_kv"),
        "experts": a("expert_count"), "experts_used": a("expert_used_count"),
        "expert_ff": a("expert_feed_forward_length"),
        "vocab": len(kv["tokenizer.ggml.tokens"]) if isinstance(kv.get("tokenizer.ggml.tokens"), list) else None,
        "quant": {"experts": (ckpt.get("experts") or {}).get("format"),
                  "dense": (ckpt.get("dense") or {}).get("projections"),
                  "tensor_types": dict(by_type.most_common())},
        "abilities": abilities,
        "sampling": sampling_defaults(meta),
        "format": f"{meta.get('format')} v{meta.get('version')}",
        "converter": (meta.get("converter") or {}).get("tool"),
        "checkpoint": ckpt.get("dir"),
        "source_files": len(meta.get("sources") or []),
        "tensors": len(tensors),
        "sections": sections,
    }
    header = {k: _short(v) for k, v in meta.items() if k not in ("gguf_kv", "tensors")}
    header["tensors"] = f"[{len(tensors)} tensors]"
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
