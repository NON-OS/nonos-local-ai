"""One server at the delta in LLAMA_MOE_ROUTE_BIAS: the 300-word answer twice, tok/s, answer hash, cache hit rate."""
import hashlib, json, os, re, signal, subprocess, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path.home() / "nonos-local-ai/server"))
import power
R = Path(__file__).parent
d, rnd = sys.argv[1], sys.argv[2]
M = Path.home() / "local-ai/models/qwen38-flash-next-uncensored-iq2xs"
args = [os.environ["BIN"], "-m", str(M / "IQ2_XS/Qwen3.8-Flash-Next-GSQ-RCO-abliterated-IQ2_XS-00001-of-00002.gguf"),
        "--cpu-moe", "--lazy-mode", "on", "--jinja", "-c", "8192", "-np", "1", "-md", str(M / "mtp-Qwen3.8-Flash-Next-Q4_0.gguf"),
        "--spec-type", "draft-mtp", "--spec-draft-n-max", "6", "-ub", "8", "--moe-cache-mib", "10240", "--no-webui",
        "--host", "127.0.0.1", "--port", "8097"]
logp = R / f"engine-{d}-{rnd}.log"
srv = subprocess.Popen(args, stdout=open(logp, "w"), stderr=subprocess.STDOUT)
def post(body):
    req = urllib.request.Request("http://127.0.0.1:8097/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=1800))
WAL = ("Explain how a write-ahead log keeps a database consistent after a crash. Cover the log record format, "
       "fsync ordering, checkpoints and recovery. Write about 300 words.")
NT = {"chat_template_kwargs": {"enable_thinking": False}}
rows = []
try:
    for _ in range(600):
        try: urllib.request.urlopen("http://127.0.0.1:8097/health", timeout=2); break
        except Exception: time.sleep(1)
    post({"messages": [{"role": "user", "content": "Explain how a lighthouse keeper prepares for a storm."}], "max_tokens": 96, "temperature": 0, **NT})
    for rep in (1, 2):
        th = power.thermal_level()
        r = post({"messages": [{"role": "user", "content": WAL}], "max_tokens": 384, "temperature": 0, "seed": 7, "cache_prompt": False, "speculative.n_max": 3, **NT})
        t = r["timings"]; txt = r["choices"][0]["message"]["content"]
        rows.append({"delta": float(d), "round": rnd, "rep": rep, "tok_s": round(t["predicted_per_second"], 2),
                     "accepted": t.get("draft_n_accepted"), "draft": t.get("draft_n"),
                     "sha": hashlib.sha256(txt.encode()).hexdigest()[:16], "thermal": th})
        (R / f"answer-{d}.txt").write_text(txt)
finally:
    srv.send_signal(signal.SIGINT); srv.wait(60)
hits = re.findall(r"ubatch <= 8: hits = \d+, misses = \d+ \(\d+ on the CPU\), hit rate = ([\d.]+)%", logp.read_text())
for row in rows:
    row["hit_rate"] = float(hits[-1]) if hits else None
    print(json.dumps(row), flush=True)
