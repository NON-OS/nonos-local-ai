"""Which words in a chat message are links the dashboard may fetch."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("NONOS_LOCAL_SANDBOX", "/tmp/nonos-test-sandbox")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
from chat_routes import links_in  # noqa: E402


class Links(unittest.TestCase):
    def test_real_links(self):
        self.assertEqual(links_in("read https://example.org/a and nonos.com please"),
                         ["https://example.org/a", "https://nonos.com"])

    def test_code_words_are_not_domains(self):
        self.assertEqual(links_in("x = re.compile(r'a'); out.append(1); obj.method()"), [])

    def test_code_blocks_are_skipped(self):
        self.assertEqual(links_in("fix this:\n```python\nurl = 'https://api.example.com/v1'\n```"), [])
        self.assertEqual(links_in("see `https://x.com/y` and https://real.org"), ["https://real.org"])

    def test_fixture_file(self):
        text = (Path(__file__).resolve().parent.parent / "bench/fixtures/edit_file.py.txt").read_text()
        self.assertEqual(links_in(text), [])


if __name__ == "__main__":
    unittest.main()
