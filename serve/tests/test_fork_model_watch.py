"""Fork: serve/fork/model_watch.py, a model file new in its folder served without a restart."""
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path

from serve.fork import model_watch


class ModelWatch(unittest.TestCase):
    def test_new_file_is_checked_and_added_bad_one_refused(self):
        with tempfile.TemporaryDirectory() as d:
            old, new, bad, missing = (Path(d) / n for n in ("old.basalt", "new.basalt", "bad.basalt", "gone.basalt"))
            for p in (old, new, bad):
                p.write_text("x")
            m = lambda p: types.SimpleNamespace(model=str(p), alias=None)
            row = lambda p: (m(p), [], ["--max-context", "4096"], [])
            reg = types.SimpleNamespace(cv=threading.Condition(), slots=[types.SimpleNamespace(name="old", svc=1)])
            added, refused, stopped = [], [], threading.Event()

            def check(mm, f, c, u):
                if mm.model == str(bad):
                    raise RuntimeError("not a model")
                return {"model": mm.model}

            def add(i, mm, cfg):
                reg.slots[i].svc = object()
                added.append((i, cfg["model"]))

            model_watch.start(stopped=stopped, registry=reg, checked=[row(old)],
                              scan=lambda: [row(old), row(new), row(bad), row(missing)], check=check,
                              refuse=lambda i, why: refused.append((i, why)), add=add, every=0.05)
            time.sleep(0.4)
            stopped.set()
            self.assertEqual(added, [(1, str(new))])          # once: seen after that
            self.assertEqual(refused, [(2, "not a model")])   # refused, and the watch went on
            self.assertEqual(reg.slots[1].max_context, 4096)
            self.assertEqual(len(reg.slots), 3)                # a missing file gets no slot


if __name__ == "__main__":
    unittest.main()
