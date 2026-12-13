#!/usr/bin/env python3
"""One command to measure the 180B on your own Mac, with the NØNOS engine.

    ~/local-ai/venv/bin/python scripts/bench_engine.py            # about 5 minutes
    ~/local-ai/venv/bin/python scripts/bench_engine.py --heat 10  # plus 10 minutes of nonstop writing

It starts the engine the way the dashboard does (expert cache sized from your RAM), then measures:
  - writing speed on the same 300-word answer three times, the number the README quotes
  - prompt reading and time to first token at 128, 512 and 2048 tokens
  - a 1000-token answer: average, slowest 100 tokens, longest pause, whole-Mac watts, joules per token
  - with --heat N: tok/s and watts every half minute for N minutes, to show throttling
The result is printed as a table and saved to bench/engine-<chip>-<ram>gb-<date>.json. It names your
chip, RAM and macOS version, nothing else about the machine. Quit other apps first, and note whether
the Mac is cool and on the charger: both change the numbers.
"""
from __future__ import annotations

import argparse
import itertools
import json
import re
import platform
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
import power
from engine import moe_cache_mib

HOME = Path.home() / "local-ai"
PORT = 8094
WAL = ("Explain how a write-ahead log keeps a database consistent after a crash. Cover the log record format, "
       "fsync ordering, checkpoints and recovery. Write about 300 words.")
ESSAY = ("Write a long, detailed essay on the history of lighthouses, from the Pharos of Alexandria to automated "
         "LED beacons. Keep writing until you reach the end.")
NO_THINK = {"chat_template_kwargs": {"enable_thinking": False}}


def sysctl(name: str) -> str:
    return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True).stdout.strip()


def post(path: str, body: dict, timeout: float = 1800) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def chat(prompt: str, tokens: int, **extra) -> dict:
    return post("/v1/chat/completions", {"messages": [{"role": "user", "content": prompt}], "max_tokens": tokens,
                                         "temperature": 0, "seed": 7, **NO_THINK, **extra})


class Watts:
    """Samples the whole Mac's draw once a second while a measurement runs."""

    def __init__(self) -> None:
        self.samples: list[float] = []
        self.stop = threading.Event()
        self.t = threading.Thread(target=self.run, daemon=True)

    def run(self) -> None:
        while not self.stop.is_set():
            p = power.read()
            if p and p.get("watts"):
                self.samples.append(p["watts"])
            time.sleep(1)

    def __enter__(self) -> Watts:
        self.t.start()
        return self

    def __exit__(self, *a) -> None:
        self.stop.set()
        self.t.join()

    @property
    def avg(self) -> float | None:
        return round(statistics.mean(self.samples), 1) if self.samples else None


def stream(prompt: str, tokens: int) -> dict:
    """A streamed answer, so each token's arrival time is known."""
    req = urllib.request.Request(
        f"http://127.0.0.1:{PORT}/v1/chat/completions", headers={"content-type": "application/json"},
        data=json.dumps({"messages": [{"role": "user", "content": prompt}], "max_tokens": tokens, "temperature": 0,
                         "seed": 7, "stream": True, "speculative.n_max": 3, **NO_THINK}).encode())
    stamps, timings = [], {}
    with Watts() as w, urllib.request.urlopen(req, timeout=3600) as r:
        for line in r:
            if not line.startswith(b"data: {"):
                continue
            x = json.loads(line[6:])
            timings = x.get("timings") or timings
            if x.get("choices") and x["choices"][0].get("delta", {}).get("content"):
                stamps.append(time.time())
    n = timings.get("predicted_n", len(stamps))
    rate = n / (timings["predicted_ms"] / 1000) if timings.get("predicted_ms") else None
    per100 = [100 / (stamps[i + 100] - stamps[i]) for i in range(0, len(stamps) - 100, 100)]
    gaps = sorted(b - a for a, b in itertools.pairwise(stamps))
    return {"tokens": n, "tok_s": round(rate, 2) if rate else None,
            "slowest_100_tok_s": round(min(per100), 1) if per100 else None,
            "pause_p99_ms": round(gaps[int(len(gaps) * .99)] * 1000) if gaps else None,
            "pause_max_ms": round(gaps[-1] * 1000) if gaps else None,
            "watts": w.avg, "joules_per_token": round(w.avg / rate, 2) if w.avg and rate else None,
            "thermal": power.THERMAL_NAMES[power.thermal_level() or 0]}


def context_memory(log: str) -> dict:
    """The context and cache sizes the engine itself printed while loading (needs -lv 4), in MiB."""
    mem: dict = {"n_ctx": None, "kv_mib": [], "recurrent_mib": None}
    if m := re.search(r"llama_context: n_ctx\s+=\s+(\d+)", log):
        mem["n_ctx"] = int(m.group(1))
    for m in re.finditer(r"llama_kv_cache: size =\s+([\d.]+) MiB \(\s*(\d+) cells,\s+(\d+) layers", log):
        mem["kv_mib"].append({"mib": float(m.group(1)), "cells": int(m.group(2)), "layers": int(m.group(3))})
    if m := re.search(r"llama_memory_recurrent: size =\s+([\d.]+) MiB", log):
        mem["recurrent_mib"] = float(m.group(1))
    mem["total_mib"] = round(sum(k["mib"] for k in mem["kv_mib"]) + (mem["recurrent_mib"] or 0), 2)
    return mem


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--heat", type=float, default=0, help="minutes of nonstop writing to measure throttling")
    ap.add_argument("--cache-gb", type=float, help="expert cache size; default: sized from this Mac's RAM")
    a = ap.parse_args()

    spec = json.loads((ROOT / "server/models.json").read_text())["qwen38fn"]
    model = HOME / spec["path"]
    gguf = model / spec["file"]
    binary = HOME / "engine/bin/llama-server"
    if not gguf.exists() or not binary.exists():
        sys.exit("needs the 180B (setup in the dashboard) and the engine (engine/build.sh)")
    cache = int(a.cache_gb * 1024) if a.cache_gb else moe_cache_mib(spec["moe_cache"])
    args = [a2.replace("{model}", str(model)) for a2 in spec["args"]]
    ram = round(int(sysctl("hw.memsize")) / 2**30)
    chip = sysctl("machdep.cpu.brand_string")
    p0 = power.read() or {}
    res = {"chip": chip, "ram_gb": ram, "macos": platform.mac_ver()[0], "cache_mib": cache,
           "on_charger": p0.get("on_ac"), "thermal_at_start": power.THERMAL_NAMES[power.thermal_level() or 0],
           "date": time.strftime("%Y-%m-%d %H:%M")}
    print(f"{chip}, {ram} GB, macOS {res['macos']}, expert cache {cache / 1024:.1f} GB, "
          f"{'charger' if res['on_charger'] else 'battery'}, {res['thermal_at_start']}", flush=True)

    out = ROOT / "bench" / f"engine-{chip.replace('Apple ', '').replace(' ', '')}-{ram}gb-{time.strftime('%Y%m%d-%H%M')}"
    out.parent.mkdir(exist_ok=True)
    with open(out.with_suffix(".log"), "w") as log:
        srv = subprocess.Popen([str(binary), "-m", str(gguf), *args, "--moe-cache-mib", str(cache),
                                "--host", "127.0.0.1", "--port", str(PORT), "--no-webui", "-lv", "4"], stdout=log, stderr=subprocess.STDOUT)
    try:
        t0 = time.time()
        while True:
            if srv.poll() is not None:
                sys.exit(f"the engine stopped while loading, see {out.with_suffix('.log')}")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2)
                break
            except Exception:
                time.sleep(1)
        res["load_s"] = round(time.time() - t0, 1)
        res["memory"] = context_memory(out.with_suffix(".log").read_text())
        print("context memory:", res["memory"], flush=True)
        chat("Explain how a lighthouse keeper prepares for a storm.", 96)   # fills the expert cache, as the dashboard does

        res["answer_300_words"] = []
        for i in range(3):
            t = chat(WAL, 384, **{"speculative.n_max": 3, "cache_prompt": False})["timings"]
            res["answer_300_words"].append(round(t["predicted_per_second"], 2))
            print(f"300-word answer, run {i + 1}: {res['answer_300_words'][-1]} tok/s", flush=True)

        text = (ROOT / "README.md").read_text()
        toks = post("/tokenize", {"content": text})["tokens"]
        res["prompt"] = []
        for n in (128, 512, 2048):
            body = post("/detokenize", {"tokens": toks[:n - 40]})["content"]
            t1 = time.time()
            t = chat(f"[{n} {time.time()}] Summarize in one word:\n{body}", 1, cache_prompt=False)["timings"]
            res["prompt"].append({"tokens": t["prompt_n"], "tok_s": round(t["prompt_per_second"], 1),
                                  "first_token_s": round(time.time() - t1, 1)})
            print(f"prompt {t['prompt_n']} tokens: {res['prompt'][-1]['tok_s']} tok/s, "
                  f"first token after {res['prompt'][-1]['first_token_s']} s", flush=True)

        res["answer_1000"] = stream(ESSAY, 1000)
        print("1000-token answer:", res["answer_1000"], flush=True)

        if a.heat:
            res["heat"] = []
            end = time.time() + a.heat * 60
            while time.time() < end:
                s = stream(ESSAY, 300)
                res["heat"].append({"minute": round(a.heat - (end - time.time()) / 60, 1), "tok_s": s["tok_s"],
                                    "watts": s["watts"], "thermal": s["thermal"]})
                print("heat:", res["heat"][-1], flush=True)
    finally:
        srv.terminate()
        srv.wait(30)
        out.with_suffix(".json").write_text(json.dumps(res, indent=1) + "\n")

    best = max(res["answer_300_words"])
    a1 = res["answer_1000"]
    print(f"\n| {chip}, {ram} GB | 300-word answer | 1000-token answer | prompt 512 | watts | J/token |")
    print("|---|---|---|---|---|---|")
    print(f"| cache {cache / 1024:.1f} GB, {res['thermal_at_start']} | {best} tok/s | {a1['tok_s']} tok/s "
          f"(slowest 100: {a1['slowest_100_tok_s']}) | {res['prompt'][1]['tok_s']} tok/s | {a1['watts']} | "
          f"{a1['joules_per_token']} |")
    print(f"\nsaved {out.with_suffix('.json')}")


if __name__ == "__main__":
    main()
