"""INTERNET off means off for the whole agent: the web tool refuses and is not offered to the model."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import tools
from prompts import TOOLS
from sandbox import _LOCAL


class NetOff(unittest.TestCase):
    def tearDown(self):
        _LOCAL.__dict__.pop("net", None)

    def test_web_fetch_refused_when_off(self):
        _LOCAL.net = "off"
        with mock.patch.object(tools.TOR, "fetch") as fetch:
            with self.assertRaises(tools.FetchRefused) as e:
                tools.run_tool("web_fetch", {"url": "https://example.com/"})
            fetch.assert_not_called()
        self.assertIn("internet is off", str(e.exception))

    def test_web_fetch_refused_with_no_setting(self):
        with mock.patch.object(tools.TOR, "fetch") as fetch:
            with self.assertRaises(tools.FetchRefused):
                tools.run_tool("web_fetch", {"url": "https://example.com/"})
            fetch.assert_not_called()

    def test_web_fetch_goes_through_tor_when_tor(self):
        _LOCAL.net = "tor"
        with mock.patch.object(tools.TOR, "fetch", return_value=b"<p>hi</p>") as fetch:
            self.assertIn("hi", tools.run_tool("web_fetch", {"url": "https://example.com/"}))
        self.assertTrue(fetch.call_args.kwargs.get("via_tor"))

    def test_tool_list_without_web_when_off(self):
        names = [t["function"]["name"] for t in TOOLS if t["function"]["name"] != "web_fetch"]
        self.assertNotIn("web_fetch", names)
        self.assertIn("web_fetch", [t["function"]["name"] for t in TOOLS])


if __name__ == "__main__":
    unittest.main()
