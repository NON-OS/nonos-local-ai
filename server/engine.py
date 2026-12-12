"""The NØNOS engine (engine/build.sh): which binary runs a model, and how big its expert cache is."""

from __future__ import annotations

import subprocess

from config import HOME


def engine_binary(m: dict) -> str:
    """Stock llama.cpp, or the NØNOS engine (engine/build.sh) for models bigger than memory."""
    if m.get("engine") != "nonos":
        return "llama-server"
    b = HOME / "engine" / "bin" / "llama-server"
    if not b.exists():
        raise FileNotFoundError("this model needs the NØNOS engine: run engine/build.sh once")
    return str(b)


def moe_cache_mib(spec: dict) -> int:
    """How much of the GPU's memory the expert cache gets, from this Mac's RAM.
    Metal lets the GPU use about three quarters of RAM; the rest of the model, the context
    and macOS need `reserve_gb` of that. Measured on 24 GB: 9 to 10 GB is fastest, 12 GB
    starts to squeeze RAM and 14 GB swaps. Never more than all the experts."""
    ram_gb = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) / 2**30
    gb = ram_gb * 0.75 - spec.get("reserve_gb", 12)
    return int(max(1, min(gb, spec.get("experts_gb", gb))) * 1024)
