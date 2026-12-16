"""Fork: the Pricing and totals dialog's "All models" line. Upstream keeps one totals file per model beside the config
(serve/totals.py), so the dialog shows only the model in use; this adds every model's file up.

The single-model file of the days before several models were served (no model in its name) is left out when a
model's own file carried it on: both start at the same second and its counts are no bigger, so adding both would count
those days twice."""
from __future__ import annotations

import json
from pathlib import Path

COUNTS = ("requests", "prompt", "reused", "written", "prompt_ms", "decode_ms")


def _rows(config: Path) -> list[dict]:
    stem = str(config.with_suffix(""))
    rows = []
    for f in sorted(Path(stem).parent.glob(Path(stem).name + ".totals*.json")):
        if f.name.endswith(".prev.json"):                # a reset's saved copy: its counts are history already left out
            continue
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or not isinstance(d.get("since"), (int, float)):
            continue
        name = f.name[len(Path(stem).name) + len(".totals"):].removesuffix(".json").strip(".")
        rows.append({"model": name or "", "since": d["since"],
                     **{k: d.get(k) or 0 for k in COUNTS if isinstance(d.get(k) or 0, (int, float))}})
    return rows


def _copies(rows: list[dict]) -> set[int]:
    """The single-model file (no model in its name) when a model's own file carried it on: the same start, and no count
    larger. Only that file: models first served at one start share their start second without being copies."""
    out = set()
    for i, a in enumerate(rows):
        if a["model"]:
            continue
        if any(b["model"] and b["since"] == a["since"] and all((a.get(k) or 0) <= (b.get(k) or 0)
                                                               for k in ("requests", "prompt", "written")) for b in rows):
            out.add(i)
    return out


def all_totals(config: Path | None) -> dict:
    if config is None:
        return {"models": [], "skipped": []}
    rows = _rows(config)
    skip = _copies(rows)
    kept = [r for i, r in enumerate(rows) if i not in skip]
    return {"models": kept, "skipped": [rows[i]["model"] or "(before per-model files)" for i in sorted(skip)],
            "since": min((r["since"] for r in kept), default=None),
            **{k: sum(r.get(k) or 0 for r in kept) for k in COUNTS}}
