"""Skills: the agent sees their names, loads a method when the task needs it, and follows it as instructions."""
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
import prompts
import skills

BUILTIN = {"code-audit", "code-review", "third-party-code", "patch-diff", "binary-triage", "debug", "evidence",
           "tests", "performance"}


def write(root: Path, name: str, text: str) -> None:
    (root / name).mkdir(parents=True, exist_ok=True)
    (root / name / "SKILL.md").write_text(text)


class Library(unittest.TestCase):
    def setUp(self):
        self.user = Path(tempfile.mkdtemp(prefix="nl-skills-"))
        self.addCleanup(shutil.rmtree, self.user, True)
        patcher = mock.patch.object(skills, "USER", self.user)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_every_built_in_skill_loads(self):
        loaded = skills.load()
        self.assertEqual(set(loaded), BUILTIN)
        for s in loaded.values():
            self.assertGreater(len(s["body"]), 500, s["name"])
            self.assertLess(len(s["when"]), 260, s["name"])        # the list stays short in the system prompt

    def test_the_catalog_has_one_line_per_skill(self):
        lines = skills.catalog().splitlines()
        self.assertEqual(len(lines), len(BUILTIN))
        self.assertTrue(all(line.startswith("- ") for line in lines))

    def test_get_returns_the_method(self):
        text = skills.get("code-audit")
        self.assertTrue(text.startswith("SKILL code-audit (built-in)"))
        self.assertIn("Gates", text)

    def test_an_unknown_name_lists_the_real_ones(self):
        text = skills.get("hack-the-planet")
        self.assertTrue(text.startswith("ERROR"))
        self.assertIn("code-review", text)

    def test_a_user_skill_is_added_and_can_replace_a_built_in_one(self):
        write(self.user, "release", "---\nname: release\ndescription: Cut a release.\n---\nTag it, build it, check it.\n")
        write(self.user, "debug", "---\nname: debug\ndescription: My own way.\n---\nPrint everything.\n")
        loaded = skills.load()
        self.assertIn("release", loaded)
        self.assertEqual(loaded["debug"]["body"], "Print everything.")
        self.assertEqual(loaded["debug"]["source"], "user")

    def test_broken_skills_are_ignored(self):
        write(self.user, "nofront", "just text\n")
        write(self.user, "wrongname", "---\nname: other\ndescription: x\n---\nbody\n")
        write(self.user, "nodesc", "---\nname: nodesc\n---\nbody\n")
        write(self.user, "Bad Name", "---\nname: Bad Name\ndescription: x\n---\nbody\n")
        self.assertEqual(set(skills.load()), BUILTIN)

    def test_the_agent_prompt_lists_the_skills(self):
        text = prompts.AGENT_SYSTEM.format(sandbox="/x", skills=skills.catalog())
        for name in BUILTIN:
            self.assertIn(f"- {name}:", text)
        self.assertIn("skill", [t["function"]["name"] for t in prompts.TOOLS])


class AgentUsesSkills(unittest.TestCase):
    def test_a_loaded_skill_is_an_instruction_not_untrusted_data(self):
        work = Path(tempfile.mkdtemp(prefix="nl-skilljob-", dir=nl.SANDBOX))
        self.addCleanup(shutil.rmtree, work, True)
        seen = []

        def fake_stream(key, msgs, **kw):
            seen.append([dict(m) for m in msgs])
            if not any(m["role"] == "assistant" for m in msgs):
                yield "tool_calls", [{"id": "c0", "name": "skill", "arguments": json.dumps({"name": "code-audit"})}]
            else:
                yield "text", "DONE: audited"

        job = nl.AGENT.new_job("audit this app", "fake", True, work)
        with mock.patch.object(nl.BACKEND, "stream", fake_stream), mock.patch.object(nl.BACKEND, "last_net", None, create=True), \
             mock.patch.object(agent, "SIGNER", None):
            try:
                nl.AGENT._run(job, max_steps=4)
            finally:
                for k in ("root", "net", "jid", "seen"):
                    nl._LOCAL.__dict__.pop(k, None)
        self.addCleanup(nl.AGENT.jobs.pop, job["id"], None)
        tool_msgs = [m for m in seen[-1] if m["role"] == "tool"]
        self.assertTrue(tool_msgs[0]["content"].startswith("SKILL code-audit"))
        self.assertNotIn("UNTRUSTED", tool_msgs[0]["content"])
        self.assertFalse(job["tainted"])
        self.assertIn("- code-audit:", seen[0][0]["content"])           # listed in the system prompt
        self.assertIn("final", [e["kind"] for e in job["events"]])


if __name__ == "__main__":
    unittest.main()
