"""The agent brain: a living plan and notes that stay in view, autonomy past the step cap, the 180B brain for
the review pass, and jobs that survive a restart on disk."""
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
import jobstore
import nonos_local as nl


class Brain(unittest.TestCase):
    def drive(self, script, *, auto=True, brain="", max_steps=60):
        work = Path(tempfile.mkdtemp(prefix="nl-brain-", dir=nl.SANDBOX))
        self.addCleanup(shutil.rmtree, work, True)
        job = nl.AGENT.new_job("build a thing", "driver", auto, work)
        job["brain"] = brain
        self.addCleanup(nl.AGENT.jobs.pop, job["id"], None)
        seen, models = [], []

        def fake_stream(key, msgs, **kw):
            seen.append([dict(m) for m in msgs])
            models.append(key)
            i = sum(1 for m in msgs if m["role"] == "assistant")
            if i < len(script):
                name, args = script[i]
                yield "tool_calls", [{"id": f"c{i}", "name": name, "arguments": json.dumps(args)}]
            else:
                yield "text", "DONE: done"

        # a hitting-the-cap job waits for the user; a watcher declines so the test never blocks
        def watcher():
            answered = set()
            while True:
                with job["cond"]:
                    job["cond"].wait(timeout=0.05)
                    for e in job["events"]:
                        if e["kind"] in ("ask_continue", "approve") and e["id"] not in answered:
                            answered.add(e["id"])
                            job["approvals"][e["id"]] = (e["kind"] == "approve")   # run tools: yes; keep going: no
                            job["cond"].notify_all()
                    if job["done"]:
                        return
        import threading as _t
        w = _t.Thread(target=watcher, daemon=True)
        with mock.patch.object(agent.power, "cool_pause", lambda *a: 0), \
             mock.patch.object(nl.BACKEND, "stream", fake_stream), \
             mock.patch.object(nl.BACKEND, "last_net", None, create=True), \
             mock.patch.object(nl.BACKEND, "complete", lambda *a, **k: "DONE: stopped"), \
             mock.patch.object(agent, "SIGNER", None):
            w.start()
            try:
                nl.AGENT._run(job, max_steps=max_steps)
            finally:
                w.join(timeout=2)
                for k in ("root", "net", "jid", "seen"):
                    nl._LOCAL.__dict__.pop(k, None)
        return job, seen, models

    def pins(self, msgs):
        return [m["content"] for m in msgs if m["role"] == "user" and m["content"].startswith("YOUR PLAN AND NOTES")]

    def test_plan_and_note_are_stored_and_pinned(self):
        job, seen, _ = self.drive([("plan", {"steps": ["[ ] build", "[ ] test"]}),
                                   ("note", {"text": "entry point is main.py"})])
        self.assertEqual(job["plan"], ["[ ] build", "[ ] test"])
        self.assertIn("entry point is main.py", job["notes"])
        self.assertTrue(any(e["kind"] == "plan" for e in job["events"]))
        last = seen[-1]
        self.assertEqual(len(self.pins(last)), 1)                 # exactly one pin, never duplicated
        self.assertIn("build", self.pins(last)[0])
        self.assertIn("entry point is main.py", self.pins(last)[0])

    def test_autonomous_job_extends_past_the_cap(self):
        with mock.patch.object(agent, "HARD_CAP", 6):
            job, _, _ = self.drive([("run", {"command": "true"})] * 30, auto=True, max_steps=2)
        self.assertTrue(any(e["kind"] == "extended" for e in job["events"]))
        self.assertTrue(any(e["kind"] == "final" for e in job["events"]))

    def test_non_auto_job_asks_before_continuing(self):
        job, _, _ = self.drive([("run", {"command": "true"})] * 30, auto=False, max_steps=2)
        self.assertTrue(any(e["kind"] == "ask_continue" for e in job["events"]))

    def test_review_runs_on_the_brain(self):
        _, _, models = self.drive([("write_file", {"path": "a.txt", "content": "x"})], brain="big180")
        self.assertIn("big180", models)                          # the review pass swapped to the brain
        self.assertEqual(models[0], "driver")                    # normal steps stay on the driver

    def test_no_brain_means_no_swap(self):
        _, _, models = self.drive([("write_file", {"path": "a.txt", "content": "x"})], brain="")
        self.assertEqual(set(models), {"driver"})

    def test_jobs_survive_a_restart(self):
        job, _, _ = self.drive([("plan", {"steps": ["[x] all done"]})])
        jobstore.save(job)
        loaded = jobstore.load_all()
        self.assertIn(job["id"], loaded)
        self.assertEqual(loaded[job["id"]]["plan"], ["[x] all done"])
        self.assertTrue(any(e["kind"] == "done" for e in loaded[job["id"]]["events"]))
        (jobstore.DIR / (job["id"] + ".json")).unlink()


if __name__ == "__main__":
    unittest.main()
