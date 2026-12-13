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
        with self.run_in(root), mock.patch("serve.fork.community.runs", return_value=[]):   # no basaltllm.com here
            rows = {m["file"]: m for m in mp.installed()}
        self.assertIsNone(rows["a.basalt"]["speed"])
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
        self.assertFalse(mp._alive(mp.os.getpid()))    # a live process, but not a downloader: a pid used again
        ours = lambda pid: str(pid) == str(mp.os.getpid())   # noqa: E731  (this test stands in for the downloader)
        with mock.patch.object(mp, "config_path", return_value=root / "config.json"), \
                mock.patch.object(mp, "_started", return_value=now - 120), mock.patch.object(mp, "_alive", ours):
            got = {d["id"] or d["path"]: d for d in mp.downloads()}
        with mock.patch.object(mp, "config_path", return_value=root / "config.json"), \
                mock.patch.object(mp, "_started", return_value=now - 30):
            served = {d["id"] or d["path"] for d in mp.downloads()}
        self.assertNotIn("y.basalt", served)         # the server started after it finished: it serves it already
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


class AnyHeader(unittest.TestCase):
    """modelinfo.info reads whatever a header holds: odd types and unknown layouts give a summary, never an error."""

    def read(self, meta, sections=("meta",)):
        import json as _json
        from unittest import mock
        from serve.fork import modelinfo

        class Fake:
            def __init__(self, path):
                self.sections = {n: (0, 10) for n in sections}

            def read(self, name):
                return meta if isinstance(meta, bytes) else _json.dumps(meta).encode()
        with tempfile.NamedTemporaryFile(suffix=".basalt") as f, mock.patch.object(modelinfo, "ModelFile", Fake):
            modelinfo._cache.clear()
            out = modelinfo.info(f.name)
        s = out["summary"]
        for k in modelinfo.EMPTY:
            self.assertIn(k, s)
        _json.dumps(out)                        # the page sends it as JSON
        return s

    def test_odd_headers(self):
        odd = [{}, [], "text", 7, None,
               {"checkpoint": "a string", "license": {"name": "MIT"}, "tensors": [{"type": "F8", "bytes": 3}, "junk"]},
               {"gguf_kv": "nope", "hf_config": [], "vision": "yes", "dflash2": True, "assistant": "small"},
               {"gguf_kv": {"general.architecture": ["x"], "x.block_count": [4, 8], "tokenizer.ggml.tokens": 5},
                "tensors": {"a": "b", "c": {"bytes": "12"}}, "sources": "one", "converter": "tool", "brand_new": True},
               {"hf_config": {"text_config": {"num_hidden_layers": "48", "vocab_size": 9, "enable_moe_block": False}},
                "checkpoint": {"experts": {"format": "nvfp4: details"}, "dense": ["Q8_0", 1]}}]
        for meta in odd:
            with self.subTest(meta=str(meta)[:60]):
                self.read(meta)
        s = self.read(odd[-1])
        self.assertEqual(s["layers"], 48)
        self.assertIsNone(s["quant"]["experts"])          # a dense model: the experts line is not its
        self.assertIn("brand new", [a["name"] for a in self.read(odd[7])["abilities"]])

    def test_damaged_meta(self):
        s = self.read(b"{not json")
        self.assertIn("could not be read", s["note"])
