"""Fork: a model file new in a configured folder (a download, a copy) is checked and served while the server runs, the
way the start does it, without a restart (FORK.md). serve/server.py starts it with one call after the models are up."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from serve.engine.flags import flag_value
from serve.startup import Slot
from serve.util.console import tagged


def start(*, stopped: threading.Event, registry, checked: list, scan: Callable[[], list],
          check: Callable[..., dict], refuse: Callable[[int, str], None], add: Callable[[int, object, dict], None],
          every: float = 10) -> threading.Thread:
    """Every `every` seconds: `scan` lists the models as server.model_settings does; each one not seen before whose file
    exists gets a slot, is checked by `check(m, file_engine, cli_engine, used)` (an error refuses it, as a ModelError
    does at the start, and the watch goes on) and is served by `add(index, m, cfg)`."""

    def watch() -> None:
        seen = {Path(m.model).resolve() for m, *_ in checked}
        while not stopped.wait(every):
            try:
                now = scan()
            except Exception:
                continue
            new = [x for x in now if Path(x[0].model).resolve() not in seen and Path(x[0].model).is_file()]
            for m, used, file_engine, cli_engine in new:
                seen.add(Path(m.model).resolve())
                name = m.alias or Path(m.model).name
                with registry.cv:
                    registry.slots.append(Slot(name, Path(m.model).name, max_context=int(
                        flag_value(cli_engine, "--max-context") or flag_value(file_engine, "--max-context") or 0)))
                    i = len(registry.slots) - 1
                try:
                    cfg = check(m, file_engine, cli_engine, used)
                except Exception as e:
                    refuse(i, str(e))
                    continue
                add(i, m, cfg)
                if registry.slots[i].svc is not None:
                    print(tagged("models", f"added {registry.slots[i].name}, new in its folder"), flush=True)

    t = threading.Thread(target=watch, daemon=True, name="model-watch")
    t.start()
    return t
