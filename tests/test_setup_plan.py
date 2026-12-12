"""First-run model planner. Run: python3 -m unittest tests.test_setup_plan"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import setup_plan as sp  # noqa: E402

CATALOG = sp.load_catalog()
GIB = 1 << 30


def mac(ram_gb, disk_gb=500, chip="Apple M5", macos="26.6", apple_silicon=True, installed=()):
    return {
        "os": "Darwin", "arch": "arm64", "chip": chip, "apple_silicon": apple_silicon,
        "mem_bytes": ram_gb * GIB, "macos": macos, "disk_free_bytes": int(disk_gb * 1e9),
        "llama_server": "/opt/homebrew/bin/llama-server", "tor": "/opt/homebrew/bin/tor",
        "venv": True, "hf": True, "home": "/x", "installed": list(installed),
    }


def chosen(p):
    return [c["id"] for c in p["chosen"]]


class Catalog(unittest.TestCase):
    def test_current_models_match_models_json(self):
        cat = sp.by_id(CATALOG)
        q = cat["qwen4u"]
        self.assertEqual(q["repo"], "AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF")
        self.assertEqual([f["name"] for f in q["files"]], [
            "Qwen4-35B-A3B-Uncensored-AD-IQ2_XS-00001-of-00002.gguf",
            "Qwen4-35B-A3B-Uncensored-AD-IQ2_XS-00002-of-00002.gguf"])
        self.assertEqual(q["files"][1]["bytes"], 11520258240)
        d = cat["deepseek"]
        self.assertEqual(d["repo"], "mradermacher/DeepSeek-V4-Pro-Qwen3.5-9B-UNCENSORED-heretic-GGUF")
        self.assertEqual(d["files"][0]["name"], "DeepSeek-V4-Pro-Qwen3.5-9B-UNCENSORED-heretic.Q6_K.gguf")
        current = json.loads(sp.MODELS_JSON.read_text())
        for k in ("qwen4u", "deepseek"):
            if k not in current:
                continue
            e = sp.registry_entry(cat[k])
            for field in ("path", "ram_gb", "tok_s", "kind", "roles"):
                self.assertEqual(e[field], current[k][field], (k, field))
            self.assertEqual(e.get("args"), current[k].get("args"), k)

    def test_every_entry_is_complete(self):
        dirs = set()
        for m in CATALOG["models"]:
            for key in ("id", "family", "repo", "files", "dir", "ram_gb", "tok_s", "roles", "quality", "label", "note"):
                self.assertIn(key, m, m.get("id"))
            for f in m["files"]:
                self.assertTrue(f["name"].endswith(".gguf"))
                self.assertGreater(f["bytes"], 1e9)
                self.assertRegex(f["sha256"], r"^[0-9a-f]{64}$")
            self.assertNotIn(m["dir"], dirs, "each model needs its own folder: the server opens the first .gguf")
            dirs.add(m["dir"])
            if m.get("engine") != "nonos":   # the NØNOS engine streams shard 1's experts from the SSD
                self.assertGreater(m["ram_gb"], m["files"][0]["bytes"] / 1e9)


class Plan(unittest.TestCase):
    def test_8gb(self):
        p = sp.plan(mac(8), CATALOG)
        self.assertEqual(chosen(p), ["deepseek4b"])
        self.assertEqual(p["rules"]["ram_headroom_gb"], 3.0)
        self.assertTrue(any(d["id"] == "deepseek-q4km" for d in p["does_not_fit"]))

    def test_16gb(self):
        self.assertEqual(chosen(sp.plan(mac(16), CATALOG)), ["deepseek", "deepseek4b"])

    def test_18gb(self):
        p = sp.plan(mac(18), CATALOG)
        self.assertEqual(chosen(p), ["deepseek", "deepseek4b"])
        self.assertIn("qwen4u", [d["id"] for d in p["does_not_fit"]])

    def test_24gb_is_the_reference_setup(self):
        p = sp.plan(mac(24), CATALOG)
        self.assertEqual(chosen(p), ["qwen4u", "deepseek"])
        self.assertEqual(p["chosen"][0]["tok_s"], 47)
        self.assertTrue(p["chosen"][0]["tok_s_measured"])
        self.assertIn("deepseek4b", [a["id"] for a in p["also_fits"]])

    def test_32gb(self):
        self.assertEqual(chosen(sp.plan(mac(32), CATALOG)), ["qwen4u-q4km", "deepseek"])

    def test_36gb(self):
        self.assertEqual(chosen(sp.plan(mac(36), CATALOG)), ["qwen4u-q5km", "deepseek"])

    def test_48gb_and_up(self):
        for ram in (48, 64, 96, 128):
            p = sp.plan(mac(ram), CATALOG)
            self.assertEqual(chosen(p), ["qwen4u-q8", "deepseek"], ram)
            self.assertEqual(p["does_not_fit"], [], ram)

    def test_ram_rule_leaves_headroom(self):
        for ram in (8, 16, 18, 24, 32, 36, 48, 64, 96, 128):
            p = sp.plan(mac(ram), CATALOG)
            head = 3 if ram == 8 else 6
            for c in p["chosen"]:
                self.assertLessEqual(c["ram_gb"], ram * GIB / 1e9 - head, (ram, c["id"]))
            self.assertLessEqual(len(p["chosen"]), 2)

    def test_low_disk_drops_the_big_model(self):
        p = sp.plan(mac(24, disk_gb=30), CATALOG)
        self.assertEqual(chosen(p), ["deepseek", "deepseek4b"])
        q = next(d for d in p["does_not_fit"] if d["id"] == "qwen4u")
        self.assertIn("disk", q["why"])
        self.assertLessEqual(p["download_gb"], 20)

    def test_low_disk_falls_back_to_smaller_quant(self):
        p = sp.plan(mac(64, disk_gb=60), CATALOG)   # 50 GB usable: Q8_0 (60) and Q6_K (54) do not fit
        self.assertEqual(chosen(p)[0], "qwen4u-q5km")

    def test_no_disk_at_all(self):
        p = sp.plan(mac(24, disk_gb=11), CATALOG)
        self.assertFalse(p["ok"])
        self.assertEqual(p["chosen"], [])
        self.assertIn("No model fits", p["refused"])

    def test_installed_models_cost_no_disk(self):
        p = sp.plan(mac(24, disk_gb=20, installed=["qwen4u", "deepseek"]), CATALOG)
        self.assertEqual(chosen(p), ["qwen4u", "deepseek"])
        self.assertEqual(p["download_gb"], 0.0)

    def test_intel_mac_is_refused(self):
        p = sp.plan(mac(32, chip="Intel(R) Core(TM) i9-9980HK", apple_silicon=False), CATALOG)
        self.assertFalse(p["ok"])
        self.assertIn("Intel", p["refused"])
        self.assertEqual(p["chosen"], [])

    def test_old_macos_is_refused(self):
        p = sp.plan(mac(24, macos="13.6.1"), CATALOG)
        self.assertFalse(p["ok"])
        self.assertIn("too old", p["refused"])
        self.assertTrue(sp.plan(mac(24, macos="14.0"), CATALOG)["ok"])

    def test_linux_is_refused(self):
        hw = mac(32)
        hw["os"] = "Linux"
        self.assertIn("macOS", sp.plan(hw, CATALOG)["refused"])

    def test_speed_scales_with_bandwidth(self):
        p = sp.plan(mac(64, chip="Apple M4 Max"), CATALOG)
        c = p["chosen"][0]
        self.assertFalse(c["tok_s_measured"])
        self.assertGreater(c["tok_s"], sp.by_id(CATALOG)[c["id"]]["tok_s"])

    def test_plan_is_pure(self):
        hw = mac(24)
        before = json.dumps(hw, sort_keys=True)
        a, b = sp.plan(hw, CATALOG), sp.plan(hw, CATALOG)
        self.assertEqual(a, b)
        self.assertEqual(json.dumps(hw, sort_keys=True), before)

    def test_report_prints(self):
        text = sp.format_plan(sp.plan(mac(24), CATALOG))
        self.assertIn("qwen4u", text)
        self.assertIn("Does not fit", text)
        self.assertIn("cannot set up", sp.format_plan(sp.plan(mac(24, macos="12.0"), CATALOG)))


class Detect(unittest.TestCase):
    def test_detect_runs_here(self):
        with tempfile.TemporaryDirectory() as d:
            hw = sp.detect(Path(d) / "not-there-yet", CATALOG)
        for key in ("os", "chip", "mem_bytes", "disk_free_bytes", "llama_server", "tor", "venv", "installed"):
            self.assertIn(key, hw)
        self.assertGreater(hw["mem_bytes"] or 0, 0)
        self.assertGreater(hw["disk_free_bytes"] or 0, 0)
        self.assertEqual(hw["installed"], [])
        json.dumps(hw)

    def test_plan_json_shape(self):
        with tempfile.TemporaryDirectory() as d:
            r = sp.plan_json(Path(d))
        self.assertEqual(set(r), {"hardware", "plan"})
        self.assertIn("chosen", r["plan"])
        json.dumps(r)


class VerifyAndRegister(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        data = b"GGUF" + b"x" * 1000
        (self.home / "models" / "t").mkdir(parents=True)
        (self.home / "models" / "t" / "a.gguf").write_bytes(data)
        self.model = {"id": "t", "dir": "models/t",
                      "files": [{"name": "a.gguf", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}]}

    def tearDown(self):
        self.tmp.cleanup()

    def test_verify_good_then_cached(self):
        log = []
        self.assertTrue(sp.verify(self.model, self.home, log=log.append))
        self.assertTrue(sp.verify(self.model, self.home, log=log.append))
        self.assertIn("checked before", log[-1])

    def test_verify_bad_hash_and_size(self):
        self.model["files"][0]["sha256"] = "0" * 64
        self.assertFalse(sp.verify(self.model, self.home, log=lambda s: None))
        self.model["files"][0]["bytes"] += 1
        self.assertFalse(sp.verify(self.model, self.home, log=lambda s: None))

    def test_installed_needs_exact_size(self):
        cat = {"models": [self.model]}
        self.assertEqual(sp.installed(cat, self.home), ["t"])
        self.model["files"][0]["bytes"] += 1
        self.assertEqual(sp.installed(cat, self.home), [])

    def test_register_merges_and_backs_up(self):
        path = self.home / "models.json"
        old = {"deepseek": {"label": "mine", "path": "x"}, "other": {"label": "keep"}}
        path.write_text(json.dumps(old))
        merged = sp.register(["qwen4u", "deepseek"], CATALOG, default="qwen4u", path=path, log=lambda s: None)
        self.assertEqual(list(merged), ["qwen4u", "deepseek", "other"])
        self.assertEqual(merged["deepseek"], old["deepseek"])   # existing entries are kept as they are
        self.assertEqual(json.loads(path.read_text()), merged)
        self.assertEqual(json.loads((self.home / "models.json.bak").read_text()), old)

    def test_register_dry_run_writes_nothing(self):
        path = self.home / "models.json"
        path.write_text("{}")
        sp.register(["deepseek4b"], CATALOG, path=path, dry_run=True, log=lambda s: None)
        self.assertEqual(path.read_text(), "{}")
        self.assertFalse((self.home / "models.json.bak").exists())


if __name__ == "__main__":
    unittest.main()
