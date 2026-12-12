"""Setup, part one: the catalog, the sizing rules, and what this machine is.
detect() also runs on Linux, so the tests run anywhere."""

from __future__ import annotations

import contextlib
import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "server" / "catalog.json"
MODELS_JSON = ROOT / "server" / "models.json"

GB = 1e9                     # model and disk sizes are decimal GB, as Hugging Face shows them
GIB = 1 << 30                # a "24 GB" Mac has 24 GiB
HEADROOM_GB = 6.0            # left for macOS and apps while one model is loaded
HEADROOM_SMALL_GB = 3.0      # on 8 GB Macs
DISK_HEADROOM_GB = 10.0
MAX_MODELS = 2               # a main model and a fast one; only one is loaded at a time
VERIFIED = ".nonos-verified.json"

# Memory bandwidth in GB/s from Apple's spec pages, lowest configuration of each chip.
# Speed scales with it; unknown chips get no speed scaling.
BANDWIDTH = {
    "M1": 68, "M1 Pro": 200, "M1 Max": 400, "M1 Ultra": 800,
    "M2": 100, "M2 Pro": 200, "M2 Max": 400, "M2 Ultra": 800,
    "M3": 100, "M3 Pro": 150, "M3 Max": 300, "M3 Ultra": 819,
    "M4": 120, "M4 Pro": 273, "M4 Max": 410,
    "M5": 153,
}


def home() -> Path:
    return Path(os.environ.get("NONOS_LOCAL_HOME", str(Path.home() / "local-ai")))


def load_catalog(path: Path = CATALOG) -> dict:
    return json.loads(Path(path).read_text())


def by_id(catalog: dict) -> dict:
    return {m["id"]: m for m in catalog["models"]}


# ---------------------------------------------------------------- detect

def _run(cmd: list[str], timeout: float = 5) -> str | None:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def _sysctl(name: str) -> str | None:
    return _run(["sysctl", "-n", name])


def _int(s: str | None) -> int | None:
    try:
        return int(s) if s is not None else None
    except ValueError:
        return None


def _existing(p: Path) -> Path:
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


def detect(models_home: Path | None = None, catalog: dict | None = None) -> dict:
    """What this machine is. Missing facts are None, never an exception."""
    h = Path(models_home) if models_home else home()
    system = platform.system()
    hw = {
        "os": system, "arch": platform.machine(), "chip": None, "apple_silicon": False,
        "p_cores": None, "e_cores": None, "gpu_cores": None, "mem_bytes": None,
        "macos": None, "home": str(h), "disk_free_bytes": None,
        "llama_server": None, "tor": None, "venv": False, "hf": False, "installed": [],
    }
    if system == "Darwin":
        hw["chip"] = _sysctl("machdep.cpu.brand_string")
        # hw.optional.arm64 is 1 on Apple Silicon even for a Python running under Rosetta
        hw["apple_silicon"] = _sysctl("hw.optional.arm64") == "1"
        hw["p_cores"] = _int(_sysctl("hw.perflevel0.physicalcpu"))
        hw["e_cores"] = _int(_sysctl("hw.perflevel1.physicalcpu"))
        hw["mem_bytes"] = _int(_sysctl("hw.memsize"))
        hw["macos"] = _run(["sw_vers", "-productVersion"])
        out = _run(["ioreg", "-r", "-c", "AGXAccelerator", "-d", "1"])
        m = re.search(r'"gpu-core-count"\s*=\s*(\d+)', out or "")
        hw["gpu_cores"] = int(m.group(1)) if m else None
    else:
        try:
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.lower().startswith(("model name", "hardware")):
                    hw["chip"] = line.split(":", 1)[1].strip()
                    break
        except OSError:
            pass
        with contextlib.suppress(ValueError, OSError, AttributeError):
            hw["mem_bytes"] = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        hw["p_cores"] = os.cpu_count()
    with contextlib.suppress(OSError):
        hw["disk_free_bytes"] = shutil.disk_usage(_existing(h)).free
    hw["llama_server"] = shutil.which("llama-server") or (
        "/opt/homebrew/bin/llama-server" if Path("/opt/homebrew/bin/llama-server").exists() else None)
    hw["tor"] = shutil.which("tor") or ("/opt/homebrew/bin/tor" if Path("/opt/homebrew/bin/tor").exists() else None)
    hw["venv"] = (h / "venv" / "bin" / "python").exists()
    hw["hf"] = (h / "venv" / "bin" / "hf").exists()
    try:
        hw["installed"] = installed(catalog or load_catalog(), h)
    except (OSError, ValueError):
        hw["installed"] = []
    return hw


def installed(catalog: dict, models_home: Path) -> list[str]:
    """Catalog ids whose files are all on disk at the expected size."""
    out = []
    for m in catalog["models"]:
        d = Path(models_home) / m["dir"]
        if all((d / f["name"]).is_file() and (d / f["name"]).stat().st_size == f["bytes"] for f in m["files"]):
            out.append(m["id"])
    return out
