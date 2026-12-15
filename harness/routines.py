"""Routines: a saved prompt that starts a new chat on a schedule (every N minutes, daily, on weekdays, weekly, or once),
in a folder or a sandbox, in its own permission mode. Kept in ~/.basalt/agent/routines.json; a thread in the agent
service starts each one when it is due, on this machine's clock, and only while the service runs. A routine the agent
proposes (the Schedule tool) is saved switched off: it runs only once the user turns it on."""
from __future__ import annotations

import json
import secrets
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from harness.store import HOME

FILE = HOME / "routines.json"
REPEATS = ("every", "daily", "weekdays", "weekly", "once")
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MODES = ("default", "auto", "bypass", "plan")      # Ask, Auto, Bypass, Plan
_lock = threading.Lock()


def load() -> list[dict]:
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return []


def _save(rs: list[dict]):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_name(".routines.json.tmp")
    tmp.write_text(json.dumps(rs, indent=2) + "\n")
    tmp.replace(FILE)


def check(r: dict) -> dict:
    """A routine as given, checked and filled in; ValueError says what is wrong in words the user can act on."""
    out = {"id": r.get("id") or secrets.token_hex(4), "name": str(r.get("name") or "").strip()[:80],
           "prompt": str(r.get("prompt") or "").strip(), "repeat": r.get("repeat") or "daily",
           "time": str(r.get("time") or "09:00").strip(), "day": str(r.get("day") or "").lower().strip(),
           "date": str(r.get("date") or "").strip(), "minutes": r.get("minutes"),
           "sandbox": bool(r.get("sandbox", not r.get("cwd"))), "cwd": str(r.get("cwd") or "").strip(),
           "mode": "auto" if r.get("mode") == "acceptEdits" else r.get("mode") or "default", "enabled": bool(r.get("enabled", True)),
           "proposed": bool(r.get("proposed")), "last_run": r.get("last_run"), "last_session": r.get("last_session"),
           "created": r.get("created") or time.time(), "chat": str(r.get("chat") or "")}   # chat: the one whose agent made it
    if not out["prompt"]:
        raise ValueError("a routine needs its prompt: the whole task, since the run sees nothing of this chat")
    if not out["name"]:
        out["name"] = out["prompt"].split("\n", 1)[0][:60]
    if out["repeat"] not in REPEATS:
        raise ValueError(f"repeat: one of {', '.join(REPEATS)}")
    if out["repeat"] == "every":
        try:
            out["minutes"] = int(out["minutes"])
        except (TypeError, ValueError):
            raise ValueError("every: how many minutes between runs (at least 10)") from None
        if out["minutes"] < 10:
            raise ValueError("every: at least 10 minutes between runs")
    else:
        out["minutes"] = None
        try:
            datetime.strptime(out["time"], "%H:%M")
        except ValueError:
            raise ValueError("time: HH:MM, 24 hour, like 07:30") from None
    if out["repeat"] == "weekly" and out["day"] not in DAYS:
        raise ValueError("weekly: a day, like monday")
    if out["repeat"] == "once":
        try:
            datetime.strptime(out["date"], "%Y-%m-%d")
        except ValueError:
            raise ValueError("once: a date, YYYY-MM-DD") from None
    if out["mode"] not in MODES:
        raise ValueError(f"mode: one of {', '.join(MODES)}")
    if not out["sandbox"]:
        p = Path(out["cwd"]).expanduser()
        if not out["cwd"] or not p.is_dir():
            raise ValueError(f"no folder {out['cwd'] or '(none given)'}: give a folder, or run it in a sandbox")
        out["cwd"] = str(p.resolve())
        from harness import access                   # it runs with that folder writable: the same folders a chat may have
        bad = access.folder_problem(out["cwd"])
        if bad:
            raise ValueError(f"{bad}; a routine runs with its folder writable")
    return out


def next_run(r: dict, after: float | None = None) -> float | None:
    """When it runs next (a timestamp), None when it never will (switched off, or a once that has run or passed)."""
    if not r.get("enabled"):
        return None
    now = datetime.fromtimestamp(after or time.time())
    if r["repeat"] == "every":
        last = r.get("last_run") or r.get("created") or time.time()
        return max(last + r["minutes"] * 60, now.timestamp())
    hh, mm = map(int, r["time"].split(":"))
    if r["repeat"] == "once":
        at = datetime.strptime(r["date"], "%Y-%m-%d").replace(hour=hh, minute=mm)
        return None if r.get("last_run") else at.timestamp()
    day = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    for k in range(8):
        at = day + timedelta(days=k)
        if at <= now:
            continue
        if r["repeat"] == "weekdays" and at.weekday() > 4:
            continue
        if r["repeat"] == "weekly" and at.weekday() != DAYS.index(r["day"]):
            continue
        return at.timestamp()
    return None


def describe(r: dict) -> str:
    if r["repeat"] == "every":
        m = r["minutes"]
        return f"Every {m // 60} hours" if m % 60 == 0 and m >= 120 else "Every hour" if m == 60 else f"Every {m} minutes"
    return {"daily": f"Every day at {r['time']}", "weekdays": f"Weekdays at {r['time']}",
            "weekly": f"Every {r['day'].capitalize()} at {r['time']}", "once": f"Once on {r['date']} at {r['time']}"}[r["repeat"]]


def listing() -> list[dict]:
    return [{**r, "when": describe(r), "next": next_run(r)} for r in load()]


def upsert(r: dict) -> dict:
    with _lock:
        rs = load()
        old = next((x for x in rs if x["id"] == r.get("id")), None)
        if old:       # an edit keeps the run history
            r = {**old, **r}
        r = check(r)
        if r["enabled"]:
            r["proposed"] = False
        rs = [x for x in rs if x["id"] != r["id"]] + [r]
        _save(rs)
        return r


def remove(rid: str):
    with _lock:
        _save([x for x in load() if x["id"] != rid])


class Scheduler:
    """Starts each due routine as a new chat. A routine missed while the service was down runs once when it comes back,
    if its time passed within the last 12 hours; older misses are skipped."""
    def __init__(self, app):
        self.app = app
        self.seen: dict[str, float] = {}       # id -> the due time this process already handled
        self.tries: dict[tuple, int] = {}      # (id, due time) -> failed starts
        threading.Thread(target=self._run, daemon=True, name="routines").start()

    def _run(self):
        while True:
            try:
                self.tick()
            except Exception as e:                # a bad routine never stops the others
                print(f"routines: {type(e).__name__}: {e}", flush=True)
            time.sleep(20)

    def tick(self):
        now = time.time()
        for r in load():
            if not r.get("enabled"):
                continue
            due = self._due(r, now)
            if due is not None and self.seen.get(r["id"]) != due:
                self.seen[r["id"]] = due                 # handled for this due time: started, or a retry is set below
                try:
                    self.start(r)
                except Exception as e:                  # said, and the other routines still run
                    print(f"routine {r.get('name') or r['id']}: could not start: {type(e).__name__}: {e}", flush=True)
                    # its due time only moves on a run: tried again in 10 minutes, three times at most for one due time
                    rid, key = r["id"], (r["id"], due)
                    self.tries[key] = self.tries.get(key, 0) + 1
                    if self.tries[key] <= 3:
                        threading.Timer(600, lambda rid=rid: self.seen.pop(rid, None)).start()
                    else:
                        print(f"routine {r.get('name') or r['id']}: gave up after 4 tries; it runs again at its next time, "
                              "or once edited or the agent restarts", flush=True)
                else:
                    self.tries = {k: v for k, v in self.tries.items() if k[0] != r["id"]}   # started: its failures forgotten

    @staticmethod
    def _due(r: dict, now: float) -> float | None:
        """The due time it should run for now, if any."""
        last = r.get("last_run") or 0
        if r["repeat"] == "every":
            at = (last or r.get("created") or now) + r["minutes"] * 60
            return at if at <= now else None
        # the most recent scheduled time at or before now, within 12 hours, not yet run
        probe = next_run({**r, "last_run": None}, now - 12 * 3600)
        best = None
        while probe is not None and probe <= now:
            best = probe
            probe = next_run({**r, "last_run": None}, probe + 1)
            if r["repeat"] == "once":
                break
        return best if best is not None and best > max(last, r.get("created") or 0) else None   # nothing from before it existed

    def start(self, r: dict) -> str:
        """A new chat running the routine's prompt now; its id."""
        app = self.app
        s = app.store.create(title=r["name"], cwd="" if r["sandbox"] else r["cwd"], root="" if r["sandbox"] else r["cwd"],
                             sandbox=r["sandbox"], mode=r["mode"], model=None, effort=None, routine=r["id"])
        try:
            agent = app.manager.attach(s)
        except Exception:
            app.store.delete(s.id)               # not started: no empty chat left for each failed try
            raise
        try:
            agent.send(f"{r['prompt']}\n\n[This chat was started by the routine \"{r['name']}\" ({describe(r).lower()}); the "
                       "user may not be watching, so finish the work and leave a clear summary of what you did and found.]")
        except Exception:
            app.store.delete(s.id)               # not started: no empty chat left for each failed try
            raise
        try:                                     # it's running now: a failure saving that mustn't start it again
            with _lock:
                rs = load()
                for x in rs:
                    if x["id"] == r["id"]:
                        x["last_run"], x["last_session"] = time.time(), s.id
                        if x["repeat"] == "once":
                            x["enabled"] = False
                _save(rs)
        except Exception as e:
            print(f"routine {r.get('name') or r['id']}: started, but its last run wasn't saved: {e}", flush=True)
        return s.id
