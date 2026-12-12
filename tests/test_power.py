"""Battery reading and the power profile."""

import plistlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import power


def raw(**over):
    d = {"CurrentCapacity": 93, "ExternalConnected": False, "IsCharging": False,
         "Temperature": 3046, "NominalChargeCapacity": 4443, "DesignCapacity": 4629,
         "CycleCount": 105, "TimeRemaining": 450,
         "PowerTelemetryData": {"SystemLoad": 5880}}
    d.update(over)
    return plistlib.dumps([d])


class Parse(unittest.TestCase):
    def test_fields(self):
        p = power.parse(raw())
        self.assertEqual(p["percent"], 93)
        self.assertFalse(p["on_ac"])
        self.assertEqual(p["watts"], 5.9)
        self.assertEqual(p["temp_c"], 30.5)
        self.assertEqual(p["health_pct"], 96)
        self.assertEqual(p["minutes_left"], 450)

    def test_unsigned_negative_is_read_as_signed(self):
        p = power.parse(raw(TimeRemaining=2**64 - 1))
        self.assertIsNone(p["minutes_left"])

    def test_no_battery(self):
        self.assertIsNone(power.parse(plistlib.dumps([])))
        self.assertIsNone(power.parse(b"not a plist"))


class Profile(unittest.TestCase):
    def test_charger(self):
        self.assertEqual(power.profile(power.parse(raw(ExternalConnected=True))), "plugged")

    def test_desktop_mac(self):
        self.assertEqual(power.profile(None), "plugged")

    def test_battery(self):
        self.assertEqual(power.profile(power.parse(raw())), "battery")

    def test_low_battery(self):
        self.assertEqual(power.profile(power.parse(raw(CurrentCapacity=4))), "saver")

    def test_low_power_mode(self):
        self.assertEqual(power.profile(power.parse(raw()), lpm=True), "saver")


class Meter(unittest.TestCase):
    def test_energy_per_token(self):
        m = power.EnergyMeter(every=0.01, reader=lambda: {"watts": 20.0}).start()
        import time
        time.sleep(0.2)
        r = m.stop(100)
        self.assertEqual(r["watts"], 20.0)
        self.assertAlmostEqual(r["j_per_token"], r["joules"] / 100, places=2)

    def test_no_samples(self):
        m = power.EnergyMeter(every=0.01, reader=lambda: None).start()
        self.assertIsNone(m.stop(10))


if __name__ == "__main__":
    unittest.main()


class Thermal(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(power.parse_thermal("com.apple.system.thermalpressurelevel 0\n"), 0)
        self.assertEqual(power.parse_thermal("com.apple.system.thermalpressurelevel 2"), 2)
        self.assertEqual(power.parse_thermal("com.apple.system.thermalpressurelevel 9"), 4)
        self.assertIsNone(power.parse_thermal(""))
        self.assertIsNone(power.parse_thermal("garbage"))

    def test_only_a_hot_mac_rests(self):
        self.assertEqual([power.cool_pause(n) for n in (None, 0, 1)], [0, 0, 0])
        self.assertGreater(power.cool_pause(2), 0)
        self.assertGreater(power.cool_pause(3), power.cool_pause(2))
