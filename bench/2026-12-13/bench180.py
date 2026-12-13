"""Measure the 180B on the NØNOS engine: prompt speed and TTFT at 128/512/2048 tokens, a sustained
1000-token answer with per-token gaps and whole-Mac watts, at a given expert-cache budget.
Usage: bench180.py <label> <cache_mib> [thermal_minutes]   writes <label>.json next to this file."""
import json, os, statistics, subprocess, sys, threading, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path.home() / "nonos-local-ai/server"))
import power  # noqa: E402

label, cache_mib = sys.argv[1], int(sys.argv[2])
thermal_min = float(sys.argv[3]) if len(sys.argv) > 3 else 0
OUT = Path(__file__).with_name(label + ".json")
M = Path.home() / "local-ai/models/qwen38-flash-next-uncensored-iq2xs"
PORT = 8093
args = [os.environ.get("BIN", str(Path.home() / "local-ai/engine/bin/llama-server")), "-m", str(M / "IQ2_XS/Qwen3.8-Flash-Next-GSQ-RCO-abliterated-IQ2_XS-00001-of-00002.gguf"),
        "--cpu-moe", "--lazy-mode", "on", "--jinja", "-c", "8192", "-np", "1", "-md", str(M / "mtp-Qwen3.8-Flash-Next-Q4_0.gguf"),
        "--spec-type", "draft-mtp", "--spec-draft-n-max", "4", "-ub", "8", "--moe-cache-mib", str(cache_mib),
        "--port", str(PORT), "--host", "127.0.0.1", "--no-webui", *os.environ.get("EXTRA", "").split()]
log = open(OUT.with_suffix(".log"), "w")
srv = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
res = {"label": label, "cache_mib": cache_mib, "args": args[1:], "started": time.strftime("%Y-%m-%d %H:%M:%S")}

def post(path, body, timeout=1800):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps(body).encode(), headers={"content-type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))

def watts_sampler(stop, out):
    while not stop.is_set():
        p = power.read() if hasattr(power, "read") else None
        if p and p.get("watts"): out.append(p["watts"])
        time.sleep(1)

try:
    for _ in range(600):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2); break
        except Exception: time.sleep(1)
    post("/v1/chat/completions", {"messages": [{"role": "user", "content": "Explain how a lighthouse keeper prepares for a storm."}],
                                   "max_tokens": 96, "temperature": 0, "chat_template_kwargs": {"enable_thinking": False}})
    if label.startswith("cool"):
        def short(n):
            r = post("/v1/chat/completions", {"messages": [{"role": "user", "content":
                "Explain how a write-ahead log keeps a database consistent after a crash. "
                "Cover the log record format, fsync ordering, checkpoints and recovery. Write about 300 words."}],
                "max_tokens": 384, "temperature": 0, "seed": 7, "speculative.n_max": 3, "cache_prompt": False,
                "chat_template_kwargs": {"enable_thinking": False}})
            t = r["timings"]
            return {"run": n, "tokens": t["predicted_n"], "tok_s": round(t["predicted_per_second"], 2),
                    "draft": t.get("draft_n"), "accepted": t.get("draft_n_accepted"), "thermal_level": power.thermal_level()}
        res["wal_384"] = [short(i) for i in (1, 2, 3)]
        for x in res["wal_384"]: print(x, flush=True)
    filler = Path.home().joinpath("nonos-local-ai/README.md").read_text()
    res["prompt"] = []
    for n in (() if label.startswith("cool") else (128, 512, 2048)):
        toks = post("/tokenize", {"content": filler})["tokens"]
        text = post("/detokenize", {"tokens": toks[:n - 40]})["content"]
        t0 = time.time()
        r = post("/v1/chat/completions", {"messages": [{"role": "user", "content": f"[{n}-{time.time()}] Summarize in one word:\n" + text}],
                                          "max_tokens": 1, "temperature": 0, "cache_prompt": False,
                                          "chat_template_kwargs": {"enable_thinking": False}})
        tm = r["timings"]
        res["prompt"].append({"target": n, "prompt_tokens": tm["prompt_n"], "prompt_tok_s": round(tm["prompt_per_second"], 1),
                              "ttft_s": round(time.time() - t0, 2)})
        print(res["prompt"][-1], flush=True)

    def sustained(tokens, prompt):
        stop, w = threading.Event(), []
        th = threading.Thread(target=watts_sampler, args=(stop, w)); th.start()
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions", headers={"content-type": "application/json"},
            data=json.dumps({"messages": [{"role": "user", "content": prompt}], "max_tokens": tokens, "temperature": 0, "stream": True,
                             "stream_options": {"include_usage": True}, "speculative.n_max": 3, "timings_per_token": False,
                             "chat_template_kwargs": {"enable_thinking": False}}).encode())
        stamps, timings, t0 = [], None, time.time()
        for line in urllib.request.urlopen(req, timeout=3600):
            if not line.startswith(b"data: ") or line.startswith(b"data: [DONE]"): continue
            x = json.loads(line[6:])
            if x.get("timings"): timings = x["timings"]
            if x.get("choices") and x["choices"][0].get("delta", {}).get("content"): stamps.append(time.time())
        stop.set(); th.join()
        gaps = [b - a for a, b in zip(stamps, stamps[1:])]
        n = timings["predicted_n"] if timings else len(stamps)
        secs = timings["predicted_ms"] / 1000 if timings else stamps[-1] - stamps[0]
        q = sorted(gaps)
        seg = [round(100 / (stamps[min(i + 100, len(stamps) - 1)] - stamps[i]), 1) for i in range(0, len(stamps) - 100, 100)]
        wav = statistics.mean(w) if w else None
        return {"tokens": n, "tok_s": round(n / secs, 2), "wall_s": round(time.time() - t0, 1),
                "per_100_tok_s": seg, "chunk_gap_ms": {"p50": round(q[len(q) // 2] * 1000, 1), "p99": round(q[int(len(q) * .99)] * 1000, 1),
                                                      "max": round(q[-1] * 1000, 1)},
                "draft_n": timings.get("draft_n") if timings else None, "draft_accepted": timings.get("draft_n_accepted") if timings else None,
                "watts_avg": round(wav, 1) if wav else None, "joules_per_token": round(wav / (n / secs), 2) if wav else None,
                "on_ac": (power.read() or {}).get("on_ac"), "thermal_level": power.thermal_level()}

    PROSE = "Write a long, detailed essay on the history of lighthouses, from the Pharos of Alexandria to automated LED beacons. Keep writing until you reach the end."
    res["sustained_1000"] = sustained(1000, PROSE); print(res["sustained_1000"], flush=True)
    if thermal_min:
        res["thermal"] = []
        end = time.time() + thermal_min * 60
        while time.time() < end:
            s = sustained(300, PROSE + f" (part {len(res['thermal']) + 1})")
            res["thermal"].append({"minute": round((thermal_min * 60 - (end - time.time())) / 60, 1), "tok_s": s["tok_s"], "watts": s["watts_avg"],
                                   "thermal_level": s["thermal_level"]})
            print(res["thermal"][-1], flush=True)
finally:
    OUT.write_text(json.dumps(res, indent=1))
    srv.terminate(); srv.wait(30)
