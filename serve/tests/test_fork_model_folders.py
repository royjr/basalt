"""Fork: a config entry whose "model" is a folder (serve/fork/model_folders.py)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from serve.config import build_parser, load_config_file  # noqa: E402

TMP = tempfile.TemporaryDirectory()


def load(models: list) -> tuple[Path, object]:
    root = Path(tempfile.mkdtemp(dir=TMP.name))
    (root / "models" / ".cache").mkdir(parents=True)
    (root / "empty").mkdir()
    for name in ("b.basalt", "a.basalt", "c.basalt", ".d.basalt", "e.basalt.part", "notes.txt"):
        (root / "models" / name).write_text("")
    (root / "config.json").write_text(json.dumps({"version": 2, "models": models}))
    return root, (lambda: load_config_file(str(root / "config.json"), build_parser()))


class ModelFolders(unittest.TestCase):
    def test_a_folder_stands_for_each_model_file_in_it(self):
        root, cfg = load([{"model": "models", "max-context": 8192},
                          {"model": "models/b.basalt", "alias": "bee", "max-context": 4096}])
        cfg, m = cfg(), root / "models"
        self.assertEqual([e.path for e in cfg.models], [str(m / "a.basalt"), str(m / "c.basalt"), str(m / "b.basalt")])
        self.assertEqual(cfg.models[0].argv, ["--model", str(m / "a.basalt"), "--alias", "a"])
        self.assertEqual(cfg.models[0].own_words, ["--max-context", "8192"])
        self.assertEqual(cfg.models[2].own_words, ["--max-context", "4096"])     # its own entry, not the folder's

    def test_a_makers_folder_names_its_models_maker_slash_file(self):
        root, cfg = load([{"model": "models"}, {"model": "models/Shockem/X.basalt", "max-context": 4096}])
        m = root / "models"
        for d, n in (("Shockem", "X.basalt"), ("SC117", "x.basalt"), (".hidden", "y.basalt")):
            (m / d).mkdir(exist_ok=True)
            (m / d / n).write_text("")
        names = {e.path: e.argv[e.argv.index("--alias") + 1] for e in cfg().models}
        self.assertEqual(names[str(m / "a.basalt")], "a")
        self.assertEqual(names[str(m / "SC117" / "x.basalt")], "SC117/x")
        self.assertEqual(names[str(m / "Shockem" / "X.basalt")], "Shockem/X")     # its own entry keeps the name
        self.assertNotIn(str(m / ".hidden" / "y.basalt"), names)

    def test_a_folder_entry_refuses_an_alias(self):
        _, cfg = load([{"model": "models", "alias": "x"}])
        with self.assertRaisesRegex(ValueError, "alias in an entry of its own"):
            cfg()

    def test_an_empty_folder_is_left_for_the_file_checks(self):
        root, cfg = load([{"model": "empty"}])
        self.assertEqual(cfg().models[0].path, str(root / "empty"))

    def test_plain_entries_are_unchanged(self):
        root, cfg = load([{"model": "models/a.basalt"}, {"model": "missing.basalt"}])
        self.assertEqual([e.path for e in cfg().models], [str(root / "models" / "a.basalt"), str(root / "missing.basalt")])

    def test_a_bad_model_value_still_gets_the_usual_error(self):
        _, cfg = load([{"model": ""}])
        with self.assertRaisesRegex(ValueError, r'models\[0\]: "model" names the model file'):
            cfg()


if __name__ == "__main__":
    unittest.main()
