"""The NØNOS engine: which binary runs a model, and how big its expert cache is on each Mac."""

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# setdefault: whichever test module imports the server first picks the sandbox for all of them
os.environ.setdefault("NONOS_LOCAL_SANDBOX", tempfile.mkdtemp(prefix="nl-sandbox-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import backend
import engine


def ram(gb):
    out = mock.Mock(stdout=str(gb * 2**30))
    return mock.patch.object(engine.subprocess, "run", return_value=out)


class CacheSize(unittest.TestCase):
    spec = {"reserve_gb": 8, "experts_gb": 33}

    def test_24_gb_mac(self):
        with ram(24):
            self.assertEqual(backend.moe_cache_mib(self.spec), 10 * 1024)

    def test_bigger_mac_gets_more(self):
        with ram(48):
            self.assertEqual(backend.moe_cache_mib(self.spec), 28 * 1024)

    def test_never_more_than_all_experts(self):
        with ram(128):
            self.assertEqual(backend.moe_cache_mib(self.spec), 33 * 1024)

    def test_small_mac_still_gets_a_cache(self):
        with ram(16):
            self.assertEqual(backend.moe_cache_mib(self.spec), 4 * 1024)
        with ram(8):
            self.assertEqual(backend.moe_cache_mib(self.spec), 1024)


class Binary(unittest.TestCase):
    def test_stock_models_use_llama_server(self):
        self.assertEqual(backend.engine_binary({}), "llama-server")

    def test_engine_models_say_how_to_build_it(self):
        with mock.patch.object(engine, "HOME", Path("/nonexistent")), self.assertRaises(FileNotFoundError) as e:
            backend.engine_binary({"engine": "nonos"})
        self.assertIn("engine/build.sh", str(e.exception))


if __name__ == "__main__":
    unittest.main()


class Footprint(unittest.TestCase):
    def test_parses_units(self):
        import sysinfo
        for text, gb in (("phys_footprint: 11 GB", 11.0), ("phys_footprint: 512 MB", 0.5), ("nothing", 0.0)):
            with mock.patch.object(sysinfo.subprocess, "run", return_value=mock.Mock(stdout=text)):
                self.assertAlmostEqual(sysinfo.footprint_gb(1), gb)


class WarmUp(unittest.TestCase):
    def test_a_dead_server_only_costs_time(self):
        # nothing listens on this port: the warm-up must not raise, the first answer is just slower
        self.assertGreaterEqual(engine.warm_up(9, "x", tokens=1), 0.0)


class DraftPerPurpose(unittest.TestCase):
    def body_for(self, purpose, spec):
        sent = {}

        def fake_open(req, timeout=0):
            sent.update(json.loads(req.data))
            return io.BytesIO(b"data: [DONE]\n")
        b = backend.Backend()
        with mock.patch.dict(backend.MODELS, {"m": spec}), mock.patch.object(b, "ensure"), \
                mock.patch.object(backend.urllib.request, "urlopen", fake_open):
            list(b.stream("m", [{"role": "user", "content": "x"}], purpose=purpose))
        return sent

    def test_agent_drafts_further_than_chat(self):
        spec = {"kind": "llama", "draft": {"chat": 3, "agent": 4}}
        self.assertEqual(self.body_for("chat", spec)["speculative.n_max"], 3)
        self.assertEqual(self.body_for("agent", spec)["speculative.n_max"], 4)

    def test_draft_with_a_confidence_cutoff(self):
        spec = {"kind": "llama", "draft": {"chat": {"n": 3, "p_min": 0.5}, "agent": 6}}
        body = self.body_for("chat", spec)
        self.assertEqual((body["speculative.n_max"], body["speculative.p_min"]), (3, 0.5))
        self.assertNotIn("speculative.p_min", self.body_for("agent", spec))

    def test_models_without_a_table_keep_the_server_default(self):
        self.assertNotIn("speculative.n_max", self.body_for("agent", {"kind": "llama"}))
