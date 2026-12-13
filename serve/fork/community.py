"""Community speeds for the Models page (FORK.md): the benchmark runs people submit to basaltllm.com (`basalt-bench
--community`), read for this machine's GPU. Each model, file or repo the page shows gets the typical (median) decode
and prefill speed of runs on the same GPU, and of that quant when the file's name says which; with none on this GPU,
the runs on any single GPU stand in, and say so.

Only the public list is fetched (nothing about this machine is sent). It is kept an hour, refreshed in the background
after that, and the page goes without these numbers when the site cannot be reached."""
from __future__ import annotations

import json
import math
import re
import statistics
import threading
import time
import urllib.request

URL = "https://basaltllm.com/api/runs"
FRESH = 3600                    # seconds a fetched list is used before it is asked for again
_cache: dict = {"at": 0.0, "runs": None}
_lock = threading.Lock()
_fetching = threading.Event()


def _num(v) -> bool:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return False
    try:                                     # json reads Infinity, and ints too big for a float overflow it
        return math.isfinite(v) and 0 < v < 1e12
    except OverflowError:
        return False


def _clean(runs) -> list[dict]:
    """Only the runs shaped as the page reads them: anyone can submit one, and one odd entry mustn't break the page."""
    out = []
    for r in runs if isinstance(runs, list) else []:
        if not (isinstance(r, dict) and isinstance(r.get("model"), str) and r["model"] and _num(r.get("decode_tps"))):
            continue
        g = r.get("gpus")
        if not (isinstance(g, list) and g and all(isinstance(x, dict) and isinstance(x.get("name"), str) for x in g)):
            continue
        if r.get("quant") is not None and not isinstance(r["quant"], str):
            continue
        out.append({**r, "prefill_16k_tps": r.get("prefill_16k_tps") if _num(r.get("prefill_16k_tps")) else None})
    return out


def _fetch():
    try:
        req = urllib.request.Request(URL, headers={"User-Agent": "basalt-models-page"})
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.load(r)
            runs = _clean(d.get("runs") if isinstance(d, dict) else None)
        with _lock:
            _cache.update(at=time.time(), runs=runs)
    except (OSError, ValueError):
        with _lock:                          # offline: try again in a few minutes, not on every request
            _cache["at"] = time.time() - FRESH + 300
    finally:
        _fetching.clear()


def runs() -> list[dict] | None:
    """The submitted runs: fetched once (waiting for it), then refreshed in the background when an hour old."""
    with _lock:
        have, age = _cache["runs"], time.time() - _cache["at"]
    if age > FRESH and not _fetching.is_set():
        _fetching.set()
        if have is None:
            _fetch()
            with _lock:
                return _cache["runs"]
        threading.Thread(target=_fetch, daemon=True).start()
    return have


def gpu_name(name: str) -> str:
    """nvidia-smi's "NVIDIA GeForce RTX 5090" as the runs name it: "RTX 5090"."""
    return re.sub(r"^NVIDIA\s+(GeForce\s+)?", "", name or "", flags=re.I).strip()


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", (s or "").lower()).strip("-")


def _starts(name: str, prefix: str) -> bool:
    """`prefix` begins `name` and ends at a boundary: Qwen4-35B-A3B begins Qwen4-35B-A3B-NVFP4, not Qwen4-35B-A3Bx."""
    return name == prefix or name.startswith(prefix + "-")


def _summary(rows: list[dict]) -> dict | None:
    rows = [r for r in rows if r.get("decode_tps")]
    if not rows:
        return None
    pre = [r["prefill_16k_tps"] for r in rows if r.get("prefill_16k_tps")]
    return {"decode": round(statistics.median(r["decode_tps"] for r in rows)),
            "prefill": round(statistics.median(pre)) if pre else None, "runs": len(rows)}


class Speeds:
    """The runs, read for one GPU; .for_file(name) and .for_repo(name) give what the page shows."""

    def __init__(self, gpu: str):
        self.gpu = gpu_name(gpu)
        self.rows = [r for r in (runs() or []) if len(r.get("gpus") or []) == 1]   # one GPU: comparable numbers
        self.models = sorted({r["model"] for r in self.rows}, key=len, reverse=True)

    def _stat(self, model: str, quants: set[str] | None = None) -> dict | None:
        """The model's runs, of these quants (normalized names) when given: this GPU's when there are any."""
        rows = [r for r in self.rows if r["model"] == model and (not quants or _norm(r.get("quant")) in quants)]
        here = [r for r in rows if r["gpus"][0]["name"] == self.gpu]
        s = _summary(here)
        if s:
            return {**s, "model": model, "quant": quants and min((r["quant"] for r in here), key=len), "gpu": self.gpu, "same_gpu": True}
        s = _summary(rows)
        return s and {**s, "model": model, "quant": quants and min((r["quant"] for r in rows), key=len), "gpu": None, "same_gpu": False}

    def _repo_models(self, repo: str) -> list[str]:
        stem = re.sub(r"-basalt$", "", _norm(repo.split("/")[-1]))
        return [m for m in self.models if _starts(stem, _norm(m)) or _starts(_norm(m), stem)]

    def for_file(self, name: str, repo: str | None = None) -> dict | None:
        """A model file (Qwen4-35B-A3B-NVFP4.basalt): its model's runs, of its quant when the name gives one. A file
        whose name is short for its model (Qwen3.8-FN-UD-IQ3_XXS) takes the model of its repo, when that is one."""
        n = _norm(name.removesuffix(".basalt").split("/")[-1])
        model = next((m for m in self.models if _starts(n, _norm(m))), None)
        rest = n[len(_norm(model)):].strip("-") if model else n
        if not model and repo:
            ms = self._repo_models(repo)
            model = ms[0] if len(ms) == 1 else None
        if not model:
            return None
        quants = {_norm(r.get("quant")) for r in self.rows if r["model"] == model and r.get("quant")}
        # every quant name the file's name holds: IQ3_XXS and UD-IQ3_XXS are the same files' runs, told apart by who ran them
        named = {q for q in quants if q and re.search(rf"(^|-){re.escape(q)}($|-)", rest)}
        return (named and self._stat(model, named)) or self._stat(model)

    def for_repo(self, repo: str) -> dict | None:
        """A repo (jesdga/Gemma-4-Basalt): the fastest of the models it is named for, on this GPU when it can."""
        found = [self._stat(m) for m in self._repo_models(repo)]
        found = [s for s in found if s]
        if not found:
            return None
        here = [s for s in found if s["same_gpu"]] or found
        best = max(here, key=lambda s: s["decode"])
        return {**best, "models": len(found)}
