"""Fork: the Pricing and totals dialog's all-models total (serve/fork/totals_all.py)."""
import json
import tempfile
import unittest
from pathlib import Path

from serve.fork.totals_all import all_totals


def put(d, name, since, requests, prompt, written, reused=0):
    (Path(d) / name).write_text(json.dumps({"since": since, "requests": requests, "prompt": prompt, "reused": reused,
                                            "written": written, "prompt_ms": 1.0, "decode_ms": 2.0}))


class AllTotals(unittest.TestCase):
    def test_every_model_added_and_the_carried_single_file_left_out(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "basalt_config.json"
            put(d, "basalt_config.totals.json", 100, 10, 1000, 50)            # the single-model days...
            put(d, "basalt_config.totals.makerold.json", 100, 40, 5000, 90)   # ...carried on in this model's file
            put(d, "basalt_config.totals.makera.json", 200, 5, 300, 7)        # first served at one start...
            put(d, "basalt_config.totals.makerb.json", 200, 3, 200, 4)        # ...with this one: not copies
            put(d, "basalt_config.totals.makera.prev.json", 50, 99, 9999, 99)  # a reset's saved copy
            (Path(d) / "basalt_config.totals.broken.json").write_text("{nope")
            t = all_totals(cfg)
            self.assertEqual(sorted(m["model"] for m in t["models"]), ["makera", "makerb", "makerold"])
            self.assertEqual(t["skipped"], ["(before per-model files)"])
            self.assertEqual((t["requests"], t["prompt"], t["written"], t["since"]), (48, 5500, 101, 100))

    def test_a_single_file_that_is_not_carried_on_counts(self):
        with tempfile.TemporaryDirectory() as d:
            put(d, "basalt_config.totals.json", 100, 10, 1000, 50)
            put(d, "basalt_config.totals.makera.json", 200, 5, 300, 7)
            t = all_totals(Path(d) / "basalt_config.json")
            self.assertEqual((t["requests"], t["skipped"]), (15, []))

    def test_no_config(self):
        self.assertEqual(all_totals(None)["models"], [])


if __name__ == "__main__":
    unittest.main()
