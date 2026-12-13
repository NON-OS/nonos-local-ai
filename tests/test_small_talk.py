"""A greeting typed into the agent gets a reply, not a new folder and a project built around the word."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
from prompts import SMALL_TALK


class SmallTalk(unittest.TestCase):
    def test_greetings_are_not_tasks(self):
        for t in ("hey", "Hey!", "heyyy", "hi", "hello?", "thanks", "thank you!", "ok", "ciao", "good morning", " yo ", "how are you", "How are you doing?", "what's up", "who are you?", "what can you do"):
            self.assertTrue(SMALL_TALK.match(t), t)

    def test_real_tasks_still_run(self):
        for t in ("hey, fix the failing tests", "fix tests", "build hey.py that prints hello", "test the parser",
                  "ok now add a README", "thanks, now refactor main.py", "how are you parsing dates? fix it"):
            self.assertFalse(SMALL_TALK.match(t), t)


if __name__ == "__main__":
    unittest.main()
