"""Battery and power for NØNOS LOCAL, read without sudo.

macOS publishes the battery controller's telemetry through IOKit (ioreg). SystemLoad is
what the whole Mac draws right now in milliwatts, on battery and on the charger alike, so
sampling it while a model writes gives the energy each token costs.

The profile decides how hard the dashboard runs the Mac:
  plugged   on the charger: keep the model loaded, full speed
  battery   on battery: free the model's memory after 10 idle minutes
  saver     under 20 %, or Low Power Mode on: free it after 3 minutes, and say so
"""
from __future__ import annotations

import plistlib
import subprocess
import threading
import time

IDLE_UNLOAD_MIN = {"plugged": None, "battery": 10, "saver": 3}
SAVER_BELOW_PCT = 20


def _signed(v):
    """ioreg hands some signed counters to us as unsigned 64-bit numbers."""
    if isinstance(v, int) and v >= 2**63:
        return v - 2**64
    return v


def parse(raw: bytes) -> dict | None:
    """The fields we use from `ioreg -rn AppleSmartBattery -a`. None on a Mac without a battery."""
    try:
        items = plistlib.loads(raw)
    except Exception:
        return None
    if not items:
        return None
    d = items[0]
    tel = d.get("PowerTelemetryData") or {}
    design = d.get("DesignCapacity") or 0
    full = d.get("NominalChargeCapacity") or d.get("AppleRawMaxCapacity") or 0
    remaining = _signed(d.get("TimeRemaining"))
    load = _signed(tel.get("SystemLoad"))
    return {
        "percent": d.get("CurrentCapacity"),
        "on_ac": bool(d.get("ExternalConnected")),
        "charging": bool(d.get("IsCharging")),
        "watts": round(load / 1000, 1) if isinstance(load, int) and load > 0 else None,
        "temp_c": round(d["Temperature"] / 100, 1) if d.get("Temperature") else None,
        "health_pct": round(100 * full / design) if design and full else None,
        "cycles": d.get("CycleCount"),
        "minutes_left": remaining if isinstance(remaining, int) and 0 < remaining < 6000 else None,
    }


def low_power_mode() -> bool:
    try:
        out = subprocess.run(["pmset", "-g"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return False
    return any(line.split()[:2] == ["lowpowermode", "1"] for line in out.splitlines())


def read() -> dict | None:
    try:
        raw = subprocess.run(["ioreg", "-rn", "AppleSmartBattery", "-a"],
                             capture_output=True, timeout=5).stdout
    except Exception:
        return None
    return parse(raw)


def profile(p: dict | None, lpm: bool = False) -> str:
    if p is None or p["on_ac"]:
        return "saver" if lpm else "plugged"
    if lpm or (p["percent"] is not None and p["percent"] < SAVER_BELOW_PCT):
        return "saver"
    return "battery"


def status() -> dict:
    p = read()
    lpm = low_power_mode()
    prof = profile(p, lpm)
    note = ""
    if prof == "saver" and p and not p["on_ac"]:
        note = (f"Battery at {p['percent']} %. macOS slows the chip this low, so answers come "
                "several times slower. Plug in for full speed.")
    elif lpm:
        note = "Low Power Mode is on. macOS caps the chip, so the model runs slower."
    return {"battery": p, "low_power_mode": lpm, "profile": prof,
            "idle_unload_min": IDLE_UNLOAD_MIN[prof], "note": note}


class EnergyMeter:
    """Samples the Mac's power draw in the background while a model writes.

        m = EnergyMeter(); m.start(); ...generate...; m.stop(tokens)
    gives joules, average watts and joules per token. The figure is the whole Mac,
    screen included, which is what the battery pays."""

    def __init__(self, every: float = 0.5, reader=read) -> None:
        self.every, self.reader = every, reader
        self.samples: list[float] = []
        self._stop = threading.Event()
        self._t: threading.Thread | None = None
        self.t0 = 0.0

    def _loop(self) -> None:
        while not self._stop.is_set():
            p = self.reader()
            if p and p.get("watts"):
                self.samples.append(p["watts"])
            self._stop.wait(self.every)

    def start(self) -> "EnergyMeter":
        self.t0 = time.time()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()
        return self

    def stop(self, tokens: int) -> dict | None:
        self._stop.set()
        if self._t:
            self._t.join(2)
        secs = time.time() - self.t0
        if not self.samples or secs <= 0:
            return None
        watts = sum(self.samples) / len(self.samples)
        joules = watts * secs
        return {"watts": round(watts, 1), "joules": round(joules, 1), "seconds": round(secs, 1),
                "j_per_token": round(joules / tokens, 3) if tokens else None,
                "tokens_per_wh": round(tokens * 3600 / joules) if joules and tokens else None}


_CACHE: dict = {"at": 0.0, "value": None}


def cached_status(max_age: float = 10) -> dict:
    """status(), read at most every `max_age` seconds: the dashboard polls every two."""
    if time.time() - _CACHE["at"] > max_age:
        _CACHE["value"], _CACHE["at"] = status(), time.time()
    return _CACHE["value"]
