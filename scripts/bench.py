#!/usr/bin/env python3
"""Reproducible speed bench for NØNOS LOCAL.

Starts its own llama-server on a spare port with the flags you give, runs three
workloads and prints what llama-server itself measured (no wall-clock guessing):

  chat   free text, 384 new tokens
  edit   return a 118-line Python file with one function renamed (the agent's
         common case: the output mostly repeats the input)
  agent  two requests that share a long prefix, like two agent steps; reports
         how much of the second prompt had to be processed again

Greedy sampling and a fixed seed, so runs can be compared. Stop the dashboard's
own model first: two copies of a 35B model do not fit in 24 GB.

  python3 scripts/bench.py --model qwen4u --label base
  python3 scripts/bench.py --model qwen4u --label ngram -- --spec-type draft-mtp,ngram-mod
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import pathlib
import platform
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "server"))
import power

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = pathlib.Path(os.environ.get("NONOS_LOCAL_HOME", pathlib.Path.home() / "local-ai"))
PORT = 8810


def post(path: str, body: dict, timeout: int = 900) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def wait_ready(proc: subprocess.Popen, limit: float = 600) -> float:
    t0 = time.time()
    while time.time() - t0 < limit:
        if proc.poll() is not None:
            raise SystemExit("llama-server exited, see the log")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2):
                return time.time() - t0
        except Exception:
            time.sleep(1)
    raise SystemExit("llama-server did not become ready")


def chat(messages: list, max_tokens: int) -> dict:
    meter = power.EnergyMeter().start()
    r = post("/v1/chat/completions", {
        "messages": messages, "max_tokens": max_tokens, "temperature": 0, "seed": 7,
        "chat_template_kwargs": {"enable_thinking": False}})
    t = r.get("timings", {})
    return {"gen_tok": t.get("predicted_n"), "gen_tok_s": round(t.get("predicted_per_second", 0), 1),
            "prompt_tok": t.get("prompt_n"), "prompt_ms": round(t.get("prompt_ms", 0)),
            "cached_tok": t.get("cache_n"),
            "draft": t.get("draft_n"), "accepted": t.get("draft_n_accepted"),
            "energy": meter.stop(t.get("predicted_n") or 0),
            "text": r["choices"][0]["message"]["content"]}


def run(model: str, extra: list[str], label: str) -> dict:
    spec = json.loads((ROOT / "server/models.json").read_text())[model]
    gguf = sorted(glob.glob(str(HOME / spec["path"] / "*.gguf")))[0]
    base = [a for a in spec.get("args", []) if a]
    # flags given on the command line replace the same flag from models.json
    for flag in [a for a in extra if a.startswith("-")]:
        if flag in base:
            i = base.index(flag)
            del base[i:i + 2]
    cmd = ["llama-server", "-m", gguf, "-ngl", "99", *base, *extra,
           "--host", "127.0.0.1", "--port", str(PORT), "--no-webui"]
    (ROOT / "bench").mkdir(exist_ok=True)
    with open(ROOT / "bench" / f"{label}.log", "w") as log:   # the server keeps its own copy of the handle
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
    try:
        load_s = wait_ready(proc)
        chat([{"role": "user", "content": "Say ok."}], 4)  # warm the weights in

        out: dict = {"label": label, "model": model, "flags": " ".join([*base, *extra]),
                     "load_s": round(load_s, 1)}
        out["chat"] = chat([{"role": "user", "content":
                             "Explain how a write-ahead log keeps a database consistent after a crash. "
                             "Cover the log record format, fsync ordering, checkpoints and recovery. "
                             "Write about 300 words."}], 384)

        src = (ROOT / "bench/fixtures/edit_file.py.txt").read_text()
        e = chat([{"role": "system", "content": "You edit code. Reply with the whole file and nothing else."},
                  {"role": "user", "content": "Rename the method `list` to `entries` everywhere in this file. "
                   "Return the complete file.\n\n```python\n" + src + "```"}], 2048)
        e["correct"] = "def entries(" in e["text"] and "def list(" not in e["text"]
        out["edit"] = e

        big = (ROOT / "bench/fixtures/agent_file.py.txt").read_text()
        sysm = {"role": "system", "content": "You are a coding agent. Project file follows.\n\n" + big}
        a1 = chat([sysm, {"role": "user", "content": "In one sentence, what does detect() return?"}], 64)
        a2 = chat([sysm, {"role": "user", "content": "In one sentence, what does detect() return?"},
                   {"role": "assistant", "content": a1["text"]},
                   {"role": "user", "content": "And in one sentence, what does plan() refuse?"}], 64)
        out["agent"] = {"step1_prompt_tok": a1["prompt_tok"], "step1_prompt_ms": a1["prompt_ms"],
                        "step2_prompt_tok": a2["prompt_tok"], "step2_prompt_ms": a2["prompt_ms"],
                        "step2_cached_tok": a2["cached_tok"]}
        for k in ("chat", "edit"):
            out[k].pop("text")
        return out
    finally:
        proc.terminate()
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            proc.kill()


def machine() -> dict:
    def sh(*c):
        try:
            return subprocess.run(c, capture_output=True, text=True, timeout=5).stdout.strip()
        except Exception:
            return ""
    batt = sh("pmset", "-g", "batt")
    return {"chip": sh("sysctl", "-n", "machdep.cpu.brand_string"),
            "ram_gb": int(sh("sysctl", "-n", "hw.memsize") or 0) // 2**30,
            "macos": platform.mac_ver()[0],
            "llama_cpp": sh("llama-server", "--version").splitlines()[-2:][0] if sh("llama-server", "--version") else "",
            "power": "ac" if "AC Power" in batt else "battery",
            "battery": power.status()}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen4u")
    ap.add_argument("--label", default="run")
    ap.add_argument("--out", default=str(ROOT / "bench/results.jsonl"))
    ap.add_argument("--cool", type=int, default=0, help="seconds to let the chip cool first")
    ap.add_argument("extra", nargs="*", help="extra llama-server flags, after --")
    a = ap.parse_args()
    time.sleep(a.cool)
    import sysinfo
    busy = sysinfo.other_model_servers(PORT)
    if busy:
        raise SystemExit(f"another model is loaded (pid {', '.join(map(str, busy))}). Two big models do not fit "
                         "together and the numbers would be wrong. Unload it first: the dashboard's UNLOAD, "
                         "or curl -X POST 127.0.0.1:7777/api/unload")
    res = run(a.model, a.extra, a.label)
    res["machine"] = machine()
    res["at"] = time.strftime("%Y-%m-%d %H:%M")
    pathlib.Path(a.out).parent.mkdir(exist_ok=True)
    with open(a.out, "a") as f:
        f.write(json.dumps(res) + "\n")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    sys.exit(main())
