import os
import unittest

from serve.fork import effort_last
from serve.models.qwen4 import Qwen4Template

MSGS = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "hi"},
        {"role": "assistant", "content": [{"type": "text", "text": "hello"}]}, {"role": "user", "content": "next"}]
TOOLS = [{"type": "function", "function": {"name": "Read", "description": "d", "parameters": {"type": "object", "properties": {}}}}]


class EffortLastTest(unittest.TestCase):
    def tearDown(self):
        effort_last.ON = False

    def test_off_without_the_engine_flag(self):
        effort_last.configure(["--max-running", "8"])
        t = Qwen4Template()
        self.assertTrue(t.render(MSGS, TOOLS, reasoning_effort="low").startswith(
            "<|im_start|>system\nReasoning effort is set to low."))

    def test_level_last_keeps_the_start(self):
        effort_last.configure(["--tail-role-token", "8678"])
        t = Qwen4Template()
        high = t.render(MSGS, TOOLS)
        for kw, level in (({"enable_thinking": False}, "off"), ({"reasoning_effort": "low"}, "low"),
                          ({"reasoning_effort": "xhigh"}, "xhigh")):
            got = t.render(MSGS, TOOLS, **kw)
            history = high[:high.rindex("<|im_start|>assistant")]
            self.assertTrue(got.startswith(history), kw)
            self.assertEqual(got[len(history):], f"<|im_start|>system\nReasoning effort is set to {level}.<|im_end|>\n"
                             "<|im_start|>assistant\n<think>" + ("</think>" if level == "off" else ""))
        self.assertEqual(t.render(MSGS, TOOLS, reasoning_effort="high"), high)


if __name__ == "__main__":
    unittest.main()
