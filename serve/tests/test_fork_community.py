"""Community speeds (serve/fork/community.py): which runs count for a file or a repo on this GPU."""
from __future__ import annotations

import unittest
from unittest import mock

from serve.fork import community


def run(model, quant, gpu, decode, prefill=1000.0):
    return {"model": model, "quant": quant, "gpus": [{"name": gpu}], "decode_tps": decode, "prefill_16k_tps": prefill}


RUNS = [run("Qwen4-35B-A3B", "NVFP4", "RTX 5090", 800), run("Qwen4-35B-A3B", "NVFP4", "RTX 5090", 900),
        run("Qwen4-35B-A3B", "NVFP4", "RTX 5090", 700), run("Qwen4-35B-A3B", "MXFP8", "RTX 5090", 600),
        run("Qwen4-35B-A3B", "NVFP4", "RTX 5080", 300), run("Qwen4-35B-A3B", "NVFP4", "RTX 5090 Laptop GPU", 100),
        {**run("Qwen4-35B-A3B", "NVFP4", "RTX 5090", 5000), "gpus": [{"name": "RTX 5090"}, {"name": "RTX 5090"}]},
        run("Qwen3.8-Flash-Next", "IQ3_XXS", "RTX 5090", 500), run("Qwen3.8-Flash-Next", "UD-IQ3_XXS", "RTX 5080", 150),
        run("Gemma-4-12B", "FP8", "RTX 5080", 200), run("Gemma-4-31B", "NVFP4", "RTX 5090", 230)]


class CommunityTest(unittest.TestCase):
    def speeds(self):
        with mock.patch.object(community, "runs", return_value=RUNS):
            return community.Speeds("NVIDIA GeForce RTX 5090")

    def test_a_file_gets_its_quant_on_this_gpu_alone(self):
        s = self.speeds().for_file("Qwen4-35B-A3B-Uncensored-NVFP4.basalt")
        self.assertEqual((s["model"], s["quant"], s["decode"], s["runs"], s["same_gpu"]), ("Qwen4-35B-A3B", "NVFP4", 800, 3, True))

    def test_a_short_file_name_takes_its_repos_model_and_pools_quant_names(self):
        s = self.speeds().for_file("Qwen3.8-FN-UD-IQ3_XXS.basalt", "jesdga/Qwen3.8-Flash-Next-Basalt")
        self.assertEqual((s["decode"], s["same_gpu"]), (500, True))

    def test_other_gpus_stand_in_and_say_so(self):
        s = self.speeds().for_file("Gemma-4-12B-it-F8.basalt")
        self.assertEqual((s["decode"], s["same_gpu"], s["gpu"]), (200, False, None))

    def test_a_repo_for_several_models_shows_the_fastest_here(self):
        s = self.speeds().for_repo("jesdga/Gemma-4-Basalt")
        self.assertEqual((s["model"], s["models"], s["same_gpu"]), ("Gemma-4-31B", 2, True))

    def test_unknown_names_and_no_list_give_nothing(self):
        self.assertIsNone(self.speeds().for_file("Mystery-7B.basalt"))
        with mock.patch.object(community, "runs", return_value=None):
            self.assertIsNone(community.Speeds("RTX 5090").for_repo("x/Qwen4-35B-A3B-Basalt"))


if __name__ == "__main__":
    unittest.main()
