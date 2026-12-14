"""basalt doctor: a port held by a Basalt server is not a problem (FORK.md). The doctor asks whether `basalt serve`
could listen; with the server already running it cannot, which is as it should be. So when the port is taken, ask the
holder: a Basalt server answers /health with "service": "basalt", and the check passes, naming it."""
from __future__ import annotations

import json
import re
import subprocess
import urllib.request


def holder(port: int) -> str:
    """The process that listens on the port, as 'name pid N', when this user may see it."""
    try:
        out = subprocess.run(["ss", "-Hltnp", f"sport = :{port}"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    m = re.search(r'users:\(\("([^"]+)",pid=(\d+)', out)
    return f"{m.group(1)} pid {m.group(2)}" if m else ""


def basalt_on(host: str, port: int) -> dict | None:
    probe = "127.0.0.1" if host in ("0.0.0.0", "", "::") else host
    try:
        with urllib.request.urlopen(f"http://{probe}:{port}/health", timeout=3) as r:
            h = json.loads(r.read())
    except (OSError, ValueError):
        return None
    return h if isinstance(h, dict) and h.get("service") == "basalt" else None


def explain(host: str, port: int, line: str | None, problems: list[str], passes: list[str]):
    """When the doctor found the port taken: a running Basalt server holding it turns the problem into a pass that
    names it; anything else gets its holder named in the problem."""
    if not line or line not in problems:
        return
    i = problems.index(line)
    who = holder(port)
    h = basalt_on(host, port)
    if h is None:
        if who:
            problems[i] = line.replace("): stop", f"; held by {who}): stop")
        return
    del problems[i]
    model = f", {h['model']} {'loaded' if h.get('loaded') else 'ready'}" if h.get("model") else ""
    passes.append(f"port {port} on {host} is held by the running Basalt server ({who or 'already up'}{model}); "
                  "`basalt restart` hands it over")


def check(host: str, port: int, line: str | None) -> tuple[str, bool, str]:
    """The doctor's port check, (id, ok, text) as serve/doctor.py's settings_checks makes them, with explain's verdict."""
    problems, passes = ([line], []) if line else ([], [f"port {port} on {host} is free"])
    explain(host, port, line, problems, passes)
    return ("port", False, problems[0]) if problems else ("port", True, passes[-1])
