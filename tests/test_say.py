"""A running agent job takes messages from the user: each is read at the start of the next step, and a message
that arrives while it finishes keeps it going instead of being lost."""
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


class Say(unittest.TestCase):
    def drive(self, script, say_at):
        """script: the tool calls, then DONE. say_at: {assistant turn index: message sent before that turn}."""
        work = Path(tempfile.mkdtemp(prefix="nl-say-", dir=nl.SANDBOX))
        self.addCleanup(shutil.rmtree, work, True)
        job = nl.AGENT.new_job("make a.txt", "fake", True, work)
        self.addCleanup(nl.AGENT.jobs.pop, job["id"], None)
        seen = []

        def fake_stream(key, msgs, **kw):
            seen.append([dict(m) for m in msgs])
            i = sum(1 for m in msgs if m["role"] == "assistant")
            if i in say_at:                           # the user types while this turn is being written
                nl.AGENT.say(job["id"], say_at.pop(i))
            if i < len(script):
                name, args = script[i]
                yield "tool_calls", [{"id": f"c{i}", "name": name, "arguments": json.dumps(args)}]
            else:
                yield "text", "DONE: finished"
        with mock.patch.object(nl.BACKEND, "stream", fake_stream), mock.patch.object(nl.BACKEND, "last_net", None, create=True), \
             mock.patch.object(agent, "SIGNER", None):
            try:
                nl.AGENT._run(job, max_steps=len(script) + 6)
            finally:
                for k in ("root", "net", "jid", "seen"):
                    nl._LOCAL.__dict__.pop(k, None)
        return job, seen

    def said(self, msgs):
        return [m["content"] for m in msgs if m["role"] == "user" and "Message from the user" in m["content"]]

    def test_a_message_reaches_the_next_step(self):
        job, seen = self.drive([("write_file", {"path": "a.txt", "content": "x"}), ("run", {"command": "cat a.txt"})],
                               {0: "use b.txt instead"})
        self.assertEqual(self.said(seen[0]), [])
        self.assertTrue(any("use b.txt instead" in t for t in self.said(seen[1])))
        self.assertTrue(any(e["kind"] == "said" for e in job["events"]))

    def test_a_message_while_finishing_is_answered_first(self):
        script = [("write_file", {"path": "a.txt", "content": "x"})]
        _, seen = self.drive(script, {1: "also add a README"})
        last = seen[-1]
        self.assertTrue(any("also add a README" in t for t in self.said(last)))
        self.assertGreater(len(seen), 2)              # it went on after the message instead of stopping at DONE

    def test_finished_jobs_and_empty_messages_are_refused(self):
        job = nl.AGENT.new_job("x", "fake", True, Path(nl.SANDBOX))
        self.addCleanup(nl.AGENT.jobs.pop, job["id"], None)
        with self.assertRaises(ValueError):
            nl.AGENT.say(job["id"], "   ")
        job["done"] = True
        with self.assertRaises(ValueError):
            nl.AGENT.say(job["id"], "hello")


if __name__ == "__main__":
    unittest.main()
