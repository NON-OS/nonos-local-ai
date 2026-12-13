"""One engine server, MTP drafter, configs interleaved round by round so heat hits them all alike."""
import hashlib, json, subprocess, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path.home() / "nonos-local-ai/server"))
import power
sys.path.insert(0, str(Path(__file__).parent))
from sweep import BASE, BIN, MTP, PORT, TASKS, post
D = Path(__file__).parent
CFG = {"prose": [(3, 0.0), (3, 0.3), (3, 0.5), (3, 0.7), (4, 0.5)],
       "edit":  [(4, 0.0), (5, 0.8), (6, 0.7), (6, 0.8), (6, 0.9)]}
log = open(D / "ab.log", "w")
srv = subprocess.Popen([BIN, *BASE, "-md", str(MTP), "--spec-type", "draft-mtp", "--spec-draft-n-max", "6"], stdout=log, stderr=subprocess.STDOUT)
out = open(D / "ab.jsonl", "a")
try:
    for _ in range(600):
        try: urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2); break
        except Exception: time.sleep(1)
    post({"messages": [{"role": "user", "content": "Explain how a lighthouse keeper prepares for a storm."}], "max_tokens": 96,
          "temperature": 0, "chat_template_kwargs": {"enable_thinking": False}})
    for rnd in (1, 2, 3):
        for task, cfgs in CFG.items():
            msgs, n = TASKS[task]
            for nmax, pmin in (cfgs if rnd % 2 else cfgs[::-1]):
                th = power.thermal_level()
                r = post({"messages": msgs, "max_tokens": n, "temperature": 0, "seed": 7, "cache_prompt": False,
                          "speculative.n_max": nmax, "speculative.p_min": pmin, "chat_template_kwargs": {"enable_thinking": False}})
                t = r["timings"]
                row = {"round": rnd, "task": task, "n_max": nmax, "p_min": pmin, "tok_s": round(t["predicted_per_second"], 2),
                       "draft": t.get("draft_n"), "accepted": t.get("draft_n_accepted"),
                       "sha": hashlib.sha256(r["choices"][0]["message"]["content"].encode()).hexdigest()[:16], "thermal": th}
                out.write(json.dumps(row) + "\n"); out.flush(); print(row, flush=True)
finally:
    srv.terminate(); srv.wait(30)
print("ALLDONE", flush=True)
