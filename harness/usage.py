"""Lifetime usage, for the Usage page: everything the model server and the agent have done, counted from what is
already on disk. The server's own totals (~/.basalt/basalt_config.totals.*.json: one file per model, kept across
restarts) give every request any client made; the chat logs give what the agent did. Each log is counted once and
kept by its size and mtime, so a second look only reads the chats that changed."""

from __future__ import annotations

import json
import re
import threading
from collections import Counter
from pathlib import Path

from harness.store import HOME

BASALT = HOME.parent                       # ~/.basalt
_cache: dict[str, tuple[float, int, dict]] = {}
_lock = threading.Lock()

ZERO = {"chats": 0, "daydreams": 0, "messages": 0, "images": 0, "replies": 0, "in": 0, "out": 0, "cached": 0,
        "think_s": 0.0, "prompt_ms": 0.0, "gen_ms": 0.0, "tools": 0, "tool_errors": 0, "by_tool": {}, "models": {},
        "read_files": 0, "read_bytes": 0, "unchanged_reads": 0, "saved_bytes": 0, "edits": 0, "writes": 0,
        "written_bytes": 0, "commands": 0, "background": 0, "web": 0, "browser": 0, "subagents": 0, "words": 0,
        "first": None, "last": None, "days": [], "longest": 0}


def _one(log: Path, meta: dict) -> dict:
    s = {k: (v.copy() if isinstance(v, (dict, list)) else v) for k, v in ZERO.items()}
    s["chats"] = 1
    s["daydreams"] = 1 if meta.get("daydream") or meta.get("was_daydream") else 0
    days, n = set(), 0
    for line in log.open(encoding="utf-8", errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        k, t = e.get("kind"), e.get("t")
        if isinstance(t, (int, float)):
            s["first"] = t if s["first"] is None else min(s["first"], t)
            s["last"] = t if s["last"] is None else max(s["last"], t)
            days.add(int(t // 86400))
        n += 1
        if k == "user":
            s["messages"] += 1
            s["images"] += len(e.get("images") or [])
        elif k == "assistant":
            s["replies"] += 1
            u = e.get("usage") or {}
            s["in"] += int(u.get("input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0)
            s["cached"] += int(u.get("cache_read_input_tokens") or 0)
            s["out"] += int(u.get("output_tokens") or 0)
            tm = e.get("timings") or {}
            s["prompt_ms"] += float(tm.get("prompt_ms") or 0)
            s["gen_ms"] += float(tm.get("predicted_ms") or 0)
            s["think_s"] += sum(float(v or 0) for v in (e.get("think_seconds") or {}).values())
            m = e.get("model")
            if m:
                s["models"][m] = s["models"].get(m, 0) + 1
            for b in e.get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text":
                    s["words"] += len((b.get("text") or "").split())
                elif b.get("type") == "tool_use":
                    name, inp = b.get("name") or "?", b.get("input") or {}
                    s["tools"] += 1
                    s["by_tool"][name] = s["by_tool"].get(name, 0) + 1
                    if name == "Write":
                        s["writes"] += 1
                        s["written_bytes"] += len(str(inp.get("content") or "").encode())
                    elif name in ("Edit", "MultiEdit"):
                        s["edits"] += 1
                    elif name == "Bash":
                        s["commands"] += 1
                        s["background"] += 1 if inp.get("run_in_background") or inp.get("background") else 0
                    elif name in ("WebFetch", "WebSearch", "Fetch", "Search"):
                        s["web"] += 1
                    elif name == "Browser":
                        s["browser"] += 1 + len(inp.get("steps") or [])
                    elif name in ("Agent", "Task", "Subagent"):
                        s["subagents"] += 1
        elif k == "tool_result":
            if e.get("is_error"):
                s["tool_errors"] += 1
            if e.get("name") == "Read":
                d = e.get("display") or {}
                if d.get("unchanged"):
                    s["unchanged_reads"] += 1
                    s["saved_bytes"] += int(d.get("saved") or 0)
                else:
                    s["read_files"] += 1
                    c = e.get("content")
                    s["read_bytes"] += len(c.encode()) if isinstance(c, str) else len(json.dumps(c))
    s["days"], s["longest"] = sorted(days), n
    return s


def _agent() -> dict:
    tot = {k: (v.copy() if isinstance(v, (dict, list)) else v) for k, v in ZERO.items()}
    days: set[int] = set()
    seen = set()
    for d in (HOME / "sessions").iterdir():
        log = d / "log.jsonl"
        if not log.is_file():
            continue
        st = log.stat()
        key = str(log)
        seen.add(key)
        with _lock:
            hit = _cache.get(key)
        if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
            one = hit[2]
        else:
            try:
                meta = json.loads((d / "meta.json").read_text())
            except (OSError, ValueError):
                meta = {}
            one = _one(log, meta)
            with _lock:
                _cache[key] = (st.st_mtime, st.st_size, one)
        for k, v in one.items():
            if k in ("first",):
                tot[k] = v if tot[k] is None else (min(tot[k], v) if v is not None else tot[k])
            elif k == "last":
                tot[k] = v if tot[k] is None else (max(tot[k], v) if v is not None else tot[k])
            elif k == "days":
                days.update(v)
            elif k == "longest":
                tot[k] = max(tot[k], v)
            elif isinstance(v, dict):
                for a, b in v.items():
                    tot[k][a] = tot[k].get(a, 0) + b
            else:
                tot[k] += v
    with _lock:
        for k in set(_cache) - seen:
            del _cache[k]
    tot["active_days"] = len(days)
    del tot["days"]
    tot["by_tool"] = dict(Counter(tot["by_tool"]).most_common())
    return tot


def _names() -> dict[str, str]:
    """The totals files are named by a squashed model name (qwen435ba3bnvfp4): back to the names the models go by."""
    out = {}
    try:
        for m in json.loads((BASALT / "basalt_config.json").read_text()).get("models") or []:
            n = Path(str(m.get("model") or "")).name.removesuffix(".basalt")
            out["".join(c for c in n.lower() if c.isalnum())] = n
        for f in (BASALT / "models").glob("*/*.basalt"):      # in a maker's folder the model is named maker/model
            n = f"{f.parent.name}/{f.stem}"
            out["".join(c for c in n.lower() if c.isalnum())] = n
            out["".join(c for c in n.lower() if c.isascii() and (c.isalnum() or c == "."))] = n   # the file's own rule
    except (OSError, ValueError, AttributeError):
        pass
    return out


PRICES = ("cost_input_per_million", "cost_output_per_million", "cost_cache_write_per_million", "cost_cache_hit_per_million")


def _cost(row: dict, price: dict) -> float:
    """What the tokens would cost at API prices: the model server's formula (serve/totals.py totals_cost). A cache price
    left empty is charged like input."""
    inp = price.get("cost_input_per_million") or 0
    cw = price.get("cost_cache_write_per_million")
    ch = price.get("cost_cache_hit_per_million")
    held = min(row.get("reused") or 0, row.get("prompt") or 0)
    return (((row.get("prompt") or 0) - held) * (inp if cw is None else cw) + held * (inp if ch is None else ch)
            + (row.get("written") or 0) * (price.get("cost_output_per_million") or 0)) / 1e6


OR = "https://openrouter.ai/api"     # public, no key: only price lists and provider policies come back, nothing is sent
OR_FILE = HOME / "openrouter-prices.json"
OR_EVERY = 24 * 3600
_or_lock = threading.Lock()
KEEPS = ("training", "trainingOpenRouter", "retainsPrompts", "canPublish")   # a provider that does any of these is out


def _get(path: str):
    import urllib.request
    req = urllib.request.Request(OR + path, headers={"User-Agent": "basalt-agent"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.load(r)


def _per_m(p: dict, k: str):
    return float(p[k]) * 1e6 if p.get(k) not in (None, "") else None


def _fetch_openrouter(wanted: list[str]) -> None:
    """The model ids (to match local builds by name), each provider's data policy, and for the models in use their
    providers' prices: Standard routing only (no flex or priority tier), and only providers that keep nothing."""
    import time
    try:
        ids = [str(m.get("id") or "") for m in _get("/v1/models").get("data") or []]
        ids = [i for i in ids if "/" in i and ":" not in i]          # :free, :tee, :batch are other offers
        pol = {p.get("slug"): p.get("dataPolicy") or {} for p in (_get("/frontend/v1/public/catalog/all-providers").get("data") or [])}
        private = {}
        for mid in wanted:
            eps = []
            for e in (_get(f"/v1/models/{mid}/endpoints").get("data") or {}).get("endpoints") or []:
                dp = pol.get(str(e.get("tag") or "").split("/")[0]) or {}
                if e.get("service_tier") or not dp.get("hasRecordedPolicy") or any(dp.get(k) for k in KEEPS):
                    continue
                pr = e.get("pricing") or {}
                if not (_per_m(pr, "prompt") or _per_m(pr, "completion")):
                    continue
                eps.append({"provider": e.get("provider_name") or e.get("tag"), "tag": e.get("tag"),
                            "cost_input_per_million": _per_m(pr, "prompt"), "cost_output_per_million": _per_m(pr, "completion"),
                            "cost_cache_hit_per_million": _per_m(pr, "input_cache_read"),
                            "cost_cache_write_per_million": _per_m(pr, "input_cache_write")})
            private[mid] = eps
        if ids:
            OR_FILE.write_text(json.dumps({"at": time.time(), "ids": ids, "private": private}))
    except Exception:                               # offline, or a list changed shape: the console's prices stand
        pass


def _openrouter(local: list[str]) -> tuple[list[str], dict]:
    """OpenRouter's model ids, and for each one a local model is a build of, its private Standard providers' prices.
    Kept a day; a stale copy is used while a fresh one is fetched behind it."""
    import time
    def read():
        try:
            return json.loads(OR_FILE.read_text())
        except (OSError, ValueError):
            return None
    d = read()
    wanted = sorted({m for n in local if (m := _match(n, (d or {}).get("ids") or []))})
    stale = d is None or time.time() - (d.get("at") or 0) > OR_EVERY or set(wanted) - set(d.get("private") or {})
    if stale and _or_lock.acquire(blocking=False):
        def run(w):
            try:
                _fetch_openrouter(w)
            finally:
                _or_lock.release()
        if d is None:                                # the first time: the ids first, then the prices, waiting for both
            run([])
            d = read()
            wanted = sorted({m for n in local if (m := _match(n, (d or {}).get("ids") or []))})
            if d and wanted and _or_lock.acquire(blocking=False):
                run(wanted)
                d = read()
        else:
            threading.Thread(target=run, args=(wanted,), daemon=True).start()
    return (d or {}).get("ids") or [], (d or {}).get("private") or {}


def _squash(n: str) -> str:
    return "".join(c for c in n.lower() if c.isalnum())


STAND_INS = {"gemma412b": "google/gemma-3-12b-it"}     # Gemma 4 12B is not on OpenRouter: its Gemma 3 namesake's price


def _match(name: str, prices) -> str | None:
    """The OpenRouter model a local one is a build of: the longest OpenRouter name inside the local one
    (Shockem/Qwen4-35B-A3B-Abliterated-NVFP4 -> qwen/qwen4-35b-a3b)."""
    name = re.sub(r"(?i)(?<=[\d.])-FN(?=-|$)", "-Flash-Next", name)   # Basalt's short name: Qwen3.8-FN is Flash-Next
    key = _squash(name.rsplit("/", 1)[-1]) if "/" in name else _squash(name)
    for local, stand_in in STAND_INS.items():        # a model OpenRouter does not serve, priced as a near one it does
        if local in key and stand_in in prices:
            return stand_in
    best = None
    for mid in prices:
        s = _squash(mid.split("/", 1)[1])
        if len(s) >= 6 and s in key and (best is None or len(s) > len(_squash(best.split("/", 1)[1]))):
            best = mid
    return best


def _server() -> dict:
    """The model server's own totals, every model it has run, and their sum. The cost prices every model at the prices
    last set in the console's Pricing and totals dialog (the newest totals file that has any), since each model keeps
    its own and a model never priced would count as free."""
    names = _names()
    models, sum_ = [], {"requests": 0, "prompt": 0, "reused": 0, "written": 0, "prompt_ms": 0.0, "decode_ms": 0.0}
    since, price, price_at = None, {}, -1.0
    for f in sorted(BASALT.glob("basalt_config.totals.*.json")):
        if f.name.endswith(".prev.json"):                # a reset's saved copy: history the reset closed
            continue
        try:
            d = json.loads(f.read_text())
            at = f.stat().st_mtime
        except (OSError, ValueError):
            continue
        if (d.get("cost_input_per_million") or d.get("cost_output_per_million")) and at > price_at:
            price, price_at = {k: d.get(k) for k in PRICES}, at
        slug = f.name[len("basalt_config.totals."):-len(".json")]
        row = {"model": names.get(slug, slug), "since": d.get("since")}
        for k in sum_:
            row[k] = d.get(k) or 0
            sum_[k] += row[k]
        if d.get("since"):
            since = d["since"] if since is None else min(since, d["since"])
        models.append(row)
    models.sort(key=lambda r: -r["requests"])
    ids, private = _openrouter([m["model"] for m in models])
    total, priced = 0.0, 0
    for m in models:          # the cheapest private Standard provider of the model it is a build of, else the console's
        mid = _match(m["model"], ids)
        eps = private.get(mid) or [] if mid else []
        best = min(eps, key=lambda e: _cost(m, e)) if eps else None
        p = best or price or None
        m["price_from"] = f"{mid} via {best['provider']}" if best else ("console" if price else None)
        m["price"] = {k: p.get(k) for k in PRICES} if p else None
        m["cost"] = round(_cost(m, p), 4) if p else None
        if p:
            total, priced = total + m["cost"], priced + 1
    return {**sum_, "since": since, "models": models, "price": price or None, "openrouter": bool(private),
            "priced": priced, "cost": round(total, 4) if priced else None}


def server_api() -> dict:
    """The model server's part alone, for the account menu's summary: no chat log is read."""
    srv = _server()
    return {"server": {k: v for k, v in srv.items() if k != "models"}, "models": len(srv["models"])}


def api() -> dict:
    srv, ag = _server(), _agent()
    for m in srv["models"]:                         # a model no longer in the config: the name the chats knew it by
        for n in ag["models"]:
            if "".join(c for c in n.lower() if c.isalnum()) == m["model"]:
                m["model"] = n
    return {"server": srv, "agent": ag}
