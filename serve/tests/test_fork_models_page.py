"""Fork: the Models page's settings and download records (serve/fork/models_page.py)."""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from serve.fork import models_page as mp  # noqa: E402

TMP = tempfile.TemporaryDirectory()


def setup(models=None, engine=None) -> Path:
    root = Path(tempfile.mkdtemp(dir=TMP.name))
    (root / "models").mkdir()
    for name in ("a.basalt", "b.basalt"):
        (root / "models" / name).write_text("")
    (root / "config.json").write_text(json.dumps({"version": 2, "models": models or [{"model": "models"}],
                                                  "engine": engine or {"kv": "nvfp4", "max-context": 8192}}))
    return root


class Settings(unittest.TestCase):
    def run_in(self, root):
        return mock.patch.object(mp, "config_path", return_value=root / "config.json")

    def entries(self, root):
        return json.loads((root / "config.json").read_text())["models"]

    def test_a_setting_makes_an_entry_of_the_models_own(self):
        root = setup()
        with self.run_in(root):
            self.assertEqual(mp.save_settings("a.basalt", {"max-context": 65536, "kv": "int8"}),
                             {"max-context": 65536, "kv": "int8"})
        self.assertEqual(self.entries(root), [{"model": "models"},
                                              {"model": "models/a.basalt", "max-context": 65536, "kv": "int8"}])
        self.assertTrue((root / "config.before-models-page.json").is_file())

    def test_emptying_every_setting_removes_the_entry(self):
        root = setup([{"model": "models"}, {"model": "models/a.basalt", "kv": "int8"}])
        with self.run_in(root):
            mp.save_settings("a.basalt", {"kv": ""})
        self.assertEqual(self.entries(root), [{"model": "models"}])

    def test_bad_values_are_refused_and_the_file_is_left_alone(self):
        root = setup()
        before = (root / "config.json").read_text()
        with self.run_in(root):
            for bad in ({"kv": "bogus"}, {"max-context": "lots"}, {"max-running": 0}, {"spec": -1}, {"gpu": "0"}):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    mp.save_settings("a.basalt", bad)
            for name in ("../a.basalt", "missing.basalt", "a.txt"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    mp.save_settings(name, {"kv": "int8"})
        self.assertEqual((root / "config.json").read_text(), before)

    def test_a_model_inherits_the_folder_entry_over_the_engine_section(self):
        root = setup([{"model": "models", "max-context": 32768}])
        with self.run_in(root):
            rows = {m["file"]: m for m in mp.installed()}
        self.assertEqual(rows["a.basalt"]["inherited"], {"kv": "nvfp4", "max-context": 32768})
        self.assertEqual(rows["a.basalt"]["settings"], {})


class Downloads(unittest.TestCase):
    def test_the_downloader_state_reads_as_running_interrupted_failed_or_done(self):
        root = setup()
        inc = root / "models" / ".incoming"
        now = int(time.time())
        for name, pid, status in (("live", mp.os.getpid(), "running"), ("dead", 999999999, "running"),
                                  ("bad", 999999999, "failed: checksum differs")):
            (inc / name).mkdir(parents=True)
            (inc / name / "x.basalt.part").write_bytes(b"x" * 100)
            (inc / name / "state").write_text(f"repo=o/r\npath=x.basalt\nsize=1000\npid={pid}\nstarted={now - 10}\n"
                                              f"start_bytes=0\nstatus={status}\n")
        (inc / "done").write_text(f"{now - 60}\to/r\t{root}/models/y.basalt\n{now - 7200}\to/r\t{root}/models/old.basalt\n")
        with mock.patch.object(mp, "config_path", return_value=root / "config.json"):
            got = {d["id"] or d["path"]: d for d in mp.downloads()}
        self.assertEqual(got["live"]["state"], "running")
        self.assertGreaterEqual(got["live"]["bytes"], 100)
        self.assertEqual(got["dead"]["state"], "interrupted")
        self.assertEqual((got["bad"]["state"], got["bad"]["error"]), ("failed", "checksum differs"))
        self.assertEqual(got["y.basalt"]["state"], "done")
        self.assertNotIn("old.basalt", got)          # an hour on, a finished one is no longer shown


class Route(unittest.TestCase):
    def handler(self, accept):
        h = mock.Mock(command="GET", headers={"Accept": accept})
        return h

    def test_models_is_the_page_for_a_browser_and_the_list_for_a_client(self):
        browser = self.handler("text/html,application/xhtml+xml,*/*;q=0.8")
        self.assertTrue(mp.route(browser, "/models"))
        browser.send_response.assert_called_with(200)
        for accept in ("application/json", "*/*", ""):
            with self.subTest(accept=accept):
                self.assertFalse(mp.route(self.handler(accept), "/models"))   # upstream answers: the model list


class Fit(unittest.TestCase):
    def test_fit_bands(self):
        with mock.patch.dict(mp._machine, gpu="g", gpu_bytes=32_000_000_000, ram_bytes=64_000_000_000):
            self.assertEqual(mp.fit(40_000_000_000), "fits")
            self.assertEqual(mp.fit(60_000_000_000), "slower")
            self.assertEqual(mp.fit(70_000_000_000), "too big")


if __name__ == "__main__":
    unittest.main()
