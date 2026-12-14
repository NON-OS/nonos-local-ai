"""The agent does not go round in circles: the same call with the same answer and no edit in between is
flagged, and after three of those it is told to finish."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("NONOS_LOCAL_SANDBOX", tempfile.mkdtemp(prefix="nl-sandbox-"))
os.environ.setdefault("NONOS_LOCAL_JOBS", tempfile.mkdtemp(prefix="nl-jobs-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import agent
import nonos_local as nl


class NoCircles(unittest.TestCase):
    def drive(self, script):
        work = Path(tempfile.mkdtemp(prefix="nl-circles-", dir=nl.SANDBOX))
        self.addCleanup(shutil.rmtree, work, True)
        seen = []

        def fake_stream(key, msgs, **kw):
            seen.append([dict(m) for m in msgs])
            i = sum(1 for m in msgs if m["role"] == "assistant")
            if i < len(script):
                name, args = script[i]
                yield "tool_calls", [{"id": f"c{i}", "name": name, "arguments": json.dumps(args)}]
            else:
                yield "text", "DONE: finished"
        job = nl.AGENT.new_job("check it", "fake", True, work)
        with mock.patch.object(nl.BACKEND, "stream", fake_stream), mock.patch.object(nl.BACKEND, "last_net", None, create=True), \
             mock.patch.object(agent, "SIGNER", None):          # never write a test receipt into the real store
            try:
                nl.AGENT._run(job, max_steps=len(script) + 3)
            finally:
                for k in ("root", "net", "jid", "seen"):
                    nl._LOCAL.__dict__.pop(k, None)
        self.addCleanup(nl.AGENT.jobs.pop, job["id"], None)
        return seen[-1]

    def test_repeated_passing_checks_are_flagged_then_stopped(self):
        msgs = self.drive([("run", {"command": "echo ok"})] * 4)
        tool_out = [m["content"] for m in msgs if m["role"] == "tool"]
        self.assertNotIn("NOTE: you already made this exact call", tool_out[0])
        self.assertTrue(all("NOTE: you already made this exact call" in t for t in tool_out[1:]))
        self.assertTrue(any(m["role"] == "user" and "Stop checking" in m["content"] for m in msgs))

    def test_an_edit_in_between_makes_a_rerun_fresh(self):
        msgs = self.drive([("run", {"command": "echo ok"}), ("write_file", {"path": "a.txt", "content": "x"}),
                           ("run", {"command": "echo ok"})])
        self.assertFalse(any("NOTE: you already" in m["content"] for m in msgs if m["role"] == "tool"))


if __name__ == "__main__":
    unittest.main()
