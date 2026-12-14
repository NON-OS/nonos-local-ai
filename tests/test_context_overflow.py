"""A long agent job never dies of a full context.

On 13 December a 180B agent job ran 18 minutes, its conversation grew past the model's 8192 tokens, and the
engine refused the next step: "request (8348 tokens) exceeds the available context size (8192 tokens)". The
character-based estimate had said it fit. Now the agent checks the engine's exact count near the limit, and if
the engine still refuses, it trims to what the engine counted and asks again; the model is not restarted."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

os.environ.setdefault("NONOS_LOCAL_SANDBOX", tempfile.mkdtemp(prefix="nl-sandbox-"))
os.environ.setdefault("NONOS_LOCAL_JOBS", tempfile.mkdtemp(prefix="nl-jobs-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import agent
import backend
import context
import nonos_local as nl

REFUSAL = {"code": 400, "type": "exceed_context_size_error", "n_prompt_tokens": 8348, "n_ctx": 8192,
           "message": "request (8348 tokens) exceeds the available context size (8192 tokens), try increasing it"}


class Parse(unittest.TestCase):
    def test_the_engine_refusal_is_recognised(self):
        over = backend.context_overflow(REFUSAL)
        self.assertEqual((over.n_prompt, over.n_ctx), (8348, 8192))

    def test_the_message_alone_is_enough(self):
        over = backend.context_overflow(REFUSAL["message"])
        self.assertEqual((over.n_prompt, over.n_ctx), (8348, 8192))

    def test_other_errors_are_not_overflows(self):
        self.assertIsNone(backend.context_overflow({"message": "Compute error."}))

    def test_a_refusal_mid_stream_does_not_restart_the_model(self):
        with mock.patch.object(backend.BACKEND, "stop") as stop:
            with self.assertRaises(backend.ContextOverflow):
                backend.BACKEND._failed(REFUSAL)
            stop.assert_not_called()

    def test_a_refusal_before_the_stream_is_a_context_overflow(self):
        err = urllib.error.HTTPError("http://x", 400, "Bad Request", {}, io.BytesIO(json.dumps({"error": REFUSAL}).encode()))
        with mock.patch.object(backend.BACKEND, "ensure"), mock.patch("urllib.request.urlopen", side_effect=err), \
             mock.patch.dict(backend.MODELS, {"fake": {"args": []}}), \
             mock.patch.object(backend.BACKEND, "request_model", return_value="fake"), \
             self.assertRaises(backend.ContextOverflow) as cm:
            list(backend.BACKEND.stream("fake", [{"role": "user", "content": "hi"}]))
        self.assertEqual(cm.exception.n_prompt, 8348)


class Budget(unittest.TestCase):
    def test_the_budget_shrinks_by_how_far_the_estimate_was_off(self):
        over = backend.ContextOverflow("", 8348, 8192)
        self.assertLess(context.shrink_budget(8192, over, 8192), 8192 * 8192 / 8348)
        self.assertGreaterEqual(context.shrink_budget(1000, over, 8192), 8192 // 4)

    def test_far_from_the_limit_the_engine_is_not_asked(self):
        count = mock.Mock(return_value=10)
        self.assertEqual(context.calibrated([{"role": "user", "content": "short"}], 8192, count), 8192)
        count.assert_not_called()

    def test_near_the_limit_a_low_estimate_is_corrected(self):
        msgs = [{"role": "user", "content": "x" * int(8192 * 3.2 * 0.8)}]
        est = context.tokens(msgs)
        self.assertEqual(context.calibrated(msgs, 8192, lambda m: est * 2), 4096)

    def test_an_engine_that_cannot_count_changes_nothing(self):
        msgs = [{"role": "user", "content": "x" * int(8192 * 3.2 * 0.8)}]
        self.assertEqual(context.calibrated(msgs, 8192, lambda m: None), 8192)


class AgentRecovers(unittest.TestCase):
    def test_a_refused_step_is_trimmed_and_asked_again(self):
        work = Path(tempfile.mkdtemp(prefix="nl-overflow-", dir=nl.SANDBOX))
        self.addCleanup(shutil.rmtree, work, True)
        big = "line of a long build log\n" * 900                  # about 7000 tokens of tool output
        calls = {"n": 0}
        sent = []

        def fake_stream(key, msgs, **kw):
            calls["n"] += 1
            sent.append(context.tokens(msgs))
            done = sum(1 for m in msgs if m["role"] == "assistant")
            if done == 1 and calls["n"] == 2:            # the engine counts more than the estimate: refuse once
                raise backend.ContextOverflow(REFUSAL["message"], 8348, 8192)
            if done == 0:
                yield "tool_calls", [{"id": "c0", "name": "run", "arguments": json.dumps({"command": "echo build"})}]
            else:
                yield "text", "DONE: built"

        job = nl.AGENT.new_job("build it", "fake", True, work)
        with mock.patch.object(nl.BACKEND, "stream", fake_stream), mock.patch.object(nl.BACKEND, "last_net", None, create=True), \
             mock.patch.object(nl.BACKEND, "count_tokens", return_value=None), \
             mock.patch.object(agent, "run_tool", return_value=big), mock.patch.object(agent, "SIGNER", None), \
             mock.patch.object(agent, "model_ctx", return_value=8192):
            try:
                nl.AGENT._run(job, max_steps=6)
            finally:
                for k in ("root", "net", "jid", "seen"):
                    nl._LOCAL.__dict__.pop(k, None)
        self.addCleanup(nl.AGENT.jobs.pop, job["id"], None)
        kinds = [e["kind"] for e in job["events"]]
        self.assertIn("trim", kinds)
        self.assertNotIn("error", kinds, [e for e in job["events"] if e["kind"] == "error"])
        self.assertIn("final", kinds)
        self.assertLess(sent[-1], sent[1])                # the retry was trimmed


if __name__ == "__main__":
    unittest.main()
