"""An agent job longer than the context: the conversation is fitted, never refused by the server."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import context


def job(n_steps: int, result_chars: int) -> list[dict]:
    msgs = [{"role": "system", "content": "s" * 3000}, {"role": "user", "content": "the task"}]
    for i in range(n_steps):
        msgs.append({"role": "assistant", "content": "", "tool_calls": [
            {"id": str(i), "type": "function", "function": {"name": "read_file", "arguments": '{"path": "a.py"}'}}]})
        msgs.append({"role": "tool", "tool_call_id": str(i), "content": f"step {i} " + "x" * result_chars})
    return msgs


class Fit(unittest.TestCase):
    def test_a_long_job_fits_8k(self):
        msgs = job(15, 6000)               # what failed live: 8348 tokens against 8192
        self.assertGreater(context.tokens(msgs), 8192)
        context.fit(msgs, 8192)
        self.assertLessEqual(context.tokens(msgs), 8192 - context.REPLY_ROOM - 1200)

    def test_task_and_newest_result_stay_whole(self):
        msgs = job(15, 6000)
        newest = msgs[-1]["content"]
        context.fit(msgs, 8192)
        self.assertEqual(msgs[1]["content"], "the task")
        self.assertEqual(msgs[-1]["content"], newest)
        self.assertRegex(msgs[3]["content"], "trimmed to fit|removed to fit")

    def test_a_short_job_is_untouched(self):
        msgs = job(3, 500)
        before = [m.get("content") for m in msgs]
        self.assertEqual(context.fit(msgs, 8192), 0)
        self.assertEqual([m.get("content") for m in msgs], before)

    def test_after_a_fit_the_next_steps_only_append(self):
        # the server's cache covers the unchanged start of the conversation; a fit that trims a
        # little at every step would make the 180B read 5000 tokens again at every step
        msgs = job(15, 6000)
        context.fit(msgs, 8192)
        for i in range(15, 18):
            before = [m.get("content") for m in msgs]
            msgs.append({"role": "assistant", "content": "", "tool_calls": [
                {"id": str(i), "type": "function", "function": {"name": "run", "arguments": '{"cmd": "ls"}'}}]})
            msgs.append({"role": "tool", "tool_call_id": str(i), "content": "x" * 900})
            self.assertEqual(context.fit(msgs, 8192), 0)
            self.assertEqual([m.get("content") for m in msgs[:len(before)]], before)

    def test_one_result_can_never_fill_the_context(self):
        self.assertLess(context.result_cap(8192), 8192 * context.CHARS_PER_TOKEN / 2)
        self.assertEqual(context.result_cap(10**6), 20000)

    def test_ctx_from_model_args(self):
        self.assertEqual(context.model_ctx({"args": ["-c", "8192"]}), 8192)
        self.assertEqual(context.model_ctx({"args": []}), 32768)
