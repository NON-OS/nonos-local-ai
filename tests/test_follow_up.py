"""A follow-up task continues the last job's project and carries what was done; a reload finds the running job."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("NONOS_LOCAL_SANDBOX", tempfile.mkdtemp(prefix="nl-sandbox-"))
os.environ.setdefault("NONOS_LOCAL_JOBS", tempfile.mkdtemp(prefix="nl-jobs-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import nonos_local as nl
import agent
from agent import followup


class FollowUp(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="nl-follow-", dir=nl.SANDBOX))
        self.addCleanup(shutil.rmtree, self.work, True)
        self.prev = nl.AGENT.new_job("build csv2json", "fake", True, self.work)
        nl.AGENT.emit(self.prev, "final", text="csv2json with 27 tests")
        self.prev["done"] = True
        self.addCleanup(lambda: [nl.AGENT.jobs.pop(j, None) for j in list(nl.AGENT.jobs)])

    def start(self, **kw):
        with mock.patch.object(nl.AGENT, "_run"):
            return nl.AGENT.jobs[nl.AGENT.start("now add a --pretty flag", "fake", auto=True, **kw)]

    def test_continues_in_the_same_folder_with_the_report(self):
        job = self.start(follow=self.prev["id"])
        self.assertEqual(job["root"], self.work)
        msg = followup(job["task"], job["prior"])
        self.assertIn("build csv2json", msg)
        self.assertIn("csv2json with 27 tests", msg)
        self.assertIn("now add a --pretty flag", msg)

    def test_a_different_folder_is_a_new_job(self):
        other = Path(tempfile.mkdtemp(prefix="nl-other-", dir=nl.SANDBOX))
        self.addCleanup(shutil.rmtree, other, True)
        with mock.patch.object(agent, "project_folder", lambda f: Path(f).resolve()):
            job = self.start(follow=self.prev["id"], folder=str(other))
        self.assertEqual(job["root"], other.resolve())
        self.assertNotIn("prior", job)

    def test_unknown_or_running_job_is_not_followed(self):
        self.prev["done"] = False
        job = self.start(follow=self.prev["id"])
        self.assertNotEqual(job["root"], self.work)
        self.assertNotIn("prior", job)
        shutil.rmtree(job["root"], True)
        job = self.start(follow="nope")
        self.assertNotIn("prior", job)
        shutil.rmtree(job["root"], True)

    def test_plain_task_is_unchanged(self):
        self.assertEqual(followup("fix it", None), "fix it")

    def test_current_finds_running_and_last(self):
        cur = nl.AGENT.current()
        self.assertIsNone(cur["running"])
        self.assertEqual(cur["last"]["id"], self.prev["id"])
        running = nl.AGENT.new_job("long job", "fake", True, self.work)
        nl.AGENT.emit(running, "step", n=1)
        time.sleep(0.01)
        self.assertEqual(nl.AGENT.current()["running"]["id"], running["id"])


if __name__ == "__main__":
    unittest.main()
