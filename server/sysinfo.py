"""What else runs on this Mac: memory in use and model programs the dashboard did not start."""

from __future__ import annotations

import os
import re
import subprocess


def other_model_servers(our_port: int) -> list[int]:
    """Model servers this dashboard did not start (a benchmark, LM Studio, Ollama...).
    Loading a second big model next to one of them runs the GPU out of memory, and
    the model then fails mid-answer. Better to say so before loading."""
    try:
        out = subprocess.run(["ps", "-Ao", "pid=,command="], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return []
    pids = []
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        prog = os.path.basename(cmd.split(" ", 1)[0])
        if prog in ("llama-server", "ollama", "mlx_lm.server", "lms") or "ollama runner" in cmd:
            if f"--port {our_port}" not in cmd:
                pids.append(int(pid))
    return pids


def memory() -> dict:
    total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout)
    vm = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
    page = int(re.search(r"page size of (\d+)", vm).group(1))

    def pages(name: str) -> int:
        m = re.search(rf"{name}:\s+(\d+)", vm)
        return int(m.group(1)) if m else 0

    used = (pages("Pages active") + pages("Pages wired down")
            + pages("Pages occupied by compressor")) * page
    return {"total_gb": round(total / 2**30, 1), "used_gb": round(used / 2**30, 1)}
