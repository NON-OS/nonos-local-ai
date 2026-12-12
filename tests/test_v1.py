"""The OpenAI-compatible /v1 door: which model an outside app gets, and who may knock."""

import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

os.environ.setdefault("NONOS_LOCAL_SANDBOX", tempfile.mkdtemp(prefix="nl-sandbox-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import nonos_local as nl  # noqa: E402


def installed(*keys):
    """Pretend exactly these models are on disk."""
    real = Path.exists

    def exists(p):
        for k, m in nl.MODELS.items():
            if p == nl.HOME / m["path"]:
                return k in keys
        return real(p)
    return mock.patch.object(Path, "exists", exists)


class PickModel(unittest.TestCase):
    def setUp(self):
        self.jobs, nl.AGENT.jobs = nl.AGENT.jobs, {}
        self.model, nl.BACKEND.model = nl.BACKEND.model, None

    def tearDown(self):
        nl.AGENT.jobs, nl.BACKEND.model = self.jobs, self.model

    def test_known_name_is_used(self):
        with installed("qwen4u", "deepseek"):
            self.assertEqual(nl.pick_model("deepseek"), "deepseek")

    def test_foreign_name_gets_loaded_model(self):
        nl.BACKEND.model = "deepseek"
        with installed("qwen4u", "deepseek"):
            self.assertEqual(nl.pick_model("gpt-4o"), "deepseek")

    def test_foreign_name_with_nothing_loaded_gets_an_installed_one(self):
        with installed("deepseek"):
            self.assertEqual(nl.pick_model(None), "deepseek")

    def test_missing_model_is_not_picked(self):
        with installed("deepseek"):
            self.assertEqual(nl.pick_model("qwen4u"), "deepseek")

    def test_nothing_installed(self):
        with installed():
            with self.assertRaises(FileNotFoundError):
                nl.pick_model("qwen4u")

    def test_running_agent_keeps_its_model(self):
        nl.AGENT.jobs = {"a": {"model": "qwen4u", "done": False}}
        with installed("qwen4u", "deepseek"):
            with self.assertRaises(PermissionError):
                nl.pick_model("deepseek")
            self.assertEqual(nl.pick_model("qwen4u"), "qwen4u")

    def test_finished_agent_does_not_block(self):
        nl.AGENT.jobs = {"a": {"model": "qwen4u", "done": True}}
        with installed("qwen4u", "deepseek"):
            self.assertEqual(nl.pick_model("deepseek"), "deepseek")

    def test_models_list_only_installed(self):
        with installed("deepseek"):
            self.assertEqual([m["id"] for m in nl.v1_models()["data"]], ["deepseek"])


class ModelFailure(unittest.TestCase):
    def test_error_mid_stream_is_reported_not_swallowed(self):
        b = nl.Backend()
        b.state = "ready"
        with mock.patch.object(b, "stop"):
            with self.assertRaises(RuntimeError) as e:
                b._failed({"message": "Compute error."})
        self.assertEqual(b.state, "error")
        self.assertIn("Compute error", str(e.exception))


class Door(unittest.TestCase):
    """A web page in the browser must not be able to use the local model."""

    @classmethod
    def setUpClass(cls):
        cls.srv = nl.ThreadingHTTPServer(("127.0.0.1", 0), nl.Handler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def status(self, path, headers=None, data=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_models_answers_locally(self):
        self.assertEqual(self.status("/v1/models"), 200)

    def test_other_origin_refused(self):
        self.assertEqual(self.status("/v1/chat/completions", {"Origin": "https://evil.example",
                                                              "content-type": "application/json"}, b"{}"), 403)

    def test_dns_rebinding_refused(self):
        self.assertEqual(self.status("/v1/models", {"Host": "evil.example"}), 403)


if __name__ == "__main__":
    unittest.main()


class TorOnly(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="nl-tor-"))
        self.patch = mock.patch.object(nl.config, "TOR_ONLY_FILE", self.home / "tor-only")
        self.patch.start()
        import http_api
        self.api_patch = mock.patch.object(http_api, "TOR_ONLY_FILE", self.home / "tor-only")
        self.api_patch.start()
        self.was = nl.TOR.enabled

    def tearDown(self):
        self.patch.stop()
        self.api_patch.stop()
        nl.TOR.enabled = self.was

    def test_lock_forces_tor_on(self):
        import http_api
        nl.TOR.enabled = False
        http_api.set_tor_only(True)
        self.assertTrue(nl.config.tor_only())
        self.assertTrue(nl.TOR.enabled)
        self.assertTrue(nl.TOR.status()["tor_only"])

    def test_fetch_never_goes_direct_when_locked(self):
        import http_api
        http_api.set_tor_only(True)
        with mock.patch.object(nl.TOR, "running", return_value=False):
            with self.assertRaises(RuntimeError) as e:
                nl.TOR.fetch("https://example.com", via_tor=False)
        self.assertIn("refusing to go direct", str(e.exception))

    def test_unlock(self):
        import http_api
        http_api.set_tor_only(True)
        http_api.set_tor_only(False)
        self.assertFalse(nl.config.tor_only())
