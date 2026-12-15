"""The activity view (GET /api/activity): everything the agent has going in one place. What works now, what waits on
the user, the background commands, the daydream, the routines coming up and what finished lately; each row says where to
open it, and what can be stopped says so."""
from __future__ import annotations

import time

DAY = 86400


def api(app) -> dict:
    from harness import daydream, routines
    from harness.server import _last_step, running_procs
    now = time.time()
    working, waiting = [], []
    for a in list(app.manager.agents.values()):
        if a.parent:
            continue
        m = a.session.meta
        row = {"id": a.session.id, "title": m.get("title") or "New chat", "since": m.get("updated") or m.get("created") or 0,
               "daydream": bool(m.get("daydream")), "routine": m.get("routine") or "", "sandbox": bool(m.get("sandbox"))}
        if m.get("waiting"):
            waiting.append(row)
        elif a.busy:
            working.append({**row, "step": _last_step(a.session)})
    procs = [p for p in running_procs(app.manager) if not p.get("foreground")]
    dd = daydream.api(app.daydream) if getattr(app, "daydream", None) else {}
    rs = routines.listing()                     # each with its "when" and "next"
    upcoming = sorted(({"id": r["id"], "name": r.get("name") or "Routine", "next": r["next"], "when": r.get("when") or "",
                        "last_run": r.get("last_run"), "last_session": r.get("last_session")}
                       for r in rs if r.get("enabled") and r.get("next")), key=lambda r: r["next"])
    ran = sorted(({"id": r["id"], "name": r.get("name") or "Routine", "at": r["last_run"], "session": r.get("last_session")}
                  for r in rs if r.get("last_run") and now - r["last_run"] < DAY), key=lambda r: -r["at"])
    busy = {r["id"] for r in working + waiting}
    recent = []
    for s in app.store.list():
        if s["id"] in busy or s.get("archived") or s.get("parent") or now - (s.get("updated") or 0) > DAY:
            continue
        recent.append({"id": s["id"], "title": s.get("title") or "New chat", "at": s.get("updated") or 0,
                       "unseen": not s.get("seen", True)})
    recent.sort(key=lambda r: -r["at"])
    return {"now": now, "working": working, "waiting": waiting, "procs": procs,
            "daydream": {"now": dd.get("now") or {}, "on": (dd.get("settings") or {}).get("on", False),
                         "fresh": [p for p in dd.get("pieces") or [] if not p.get("seen")][:3]},
            "upcoming": upcoming[:6], "ran": ran[:6], "recent": recent[:8]}
