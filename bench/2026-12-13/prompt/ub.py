"""Per -ub value: one engine server, time to first token on 515 and 2052-token prompts, then a short answer's tok/s."""
import json, os, subprocess, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path.home() / "nonos-local-ai/server")); import power
R = Path(__file__).parent
M = Path.home() / "local-ai/models/qwen38-flash-next-uncensored-iq2xs"
BIN = os.environ.get("BIN", str(Path.home() / "local-ai/engine/bin/llama-server"))
README = (Path.home() / "nonos-local-ai/README.md").read_text()
WAL = ("Explain how a write-ahead log keeps a database consistent after a crash. Cover the log record format, "
       "fsync ordering, checkpoints and recovery. Write about 300 words.")
NT = {"chat_template_kwargs": {"enable_thinking": False}, "temperature": 0, "seed": 7, "cache_prompt": False}
def post(path, b):
    q = urllib.request.Request("http://127.0.0.1:8098" + path, data=json.dumps(b).encode(), headers={"content-type": "application/json"})
    return json.load(urllib.request.urlopen(q, timeout=3600))
ub = int(sys.argv[1])
args = [BIN, "-m", str(M / "IQ2_XS/Qwen3.8-Flash-Next-GSQ-RCO-abliterated-IQ2_XS-00001-of-00002.gguf"), "--cpu-moe", "--lazy-mode", "on",
        "--jinja", "-c", "8192", "-np", "1", "-md", str(M / "mtp-Qwen3.8-Flash-Next-Q4_0.gguf"), "--spec-type", "draft-mtp",
        "--spec-draft-n-max", "6", "-ub", str(ub), "-b", str(max(ub, 512)), "--moe-cache-mib", "10240", "--no-webui",
        "--port", "8098", "--host", "127.0.0.1"]
srv = subprocess.Popen(args, stdout=open(R / f"ub{ub}.log", "w"), stderr=subprocess.STDOUT, env={**os.environ, "GGML_METAL_NO_RESIDENCY": "1"})
row = {"ub": ub}
try:
    for _ in range(600):
        try: urllib.request.urlopen("http://127.0.0.1:8098/health", timeout=2); break
        except Exception: time.sleep(1)
    post("/v1/chat/completions", {"messages": [{"role": "user", "content": "Say hi."}], "max_tokens": 16, **NT})
    toks = post("/tokenize", {"content": README})["tokens"]
    row["thermal"] = power.thermal_level()
    for n in (515, 2052):
        body = post("/detokenize", {"tokens": toks[:n - 40]})["content"]
        t1 = time.time()
        t = post("/v1/chat/completions", {"messages": [{"role": "user", "content": f"[{n} {t1}] Summarize in one word:\n{body}"}], "max_tokens": 1, **NT})["timings"]
        row[f"ttft_{n}"] = round(time.time() - t1, 1); row[f"pp_{n}"] = round(t["prompt_per_second"], 1)
    t = post("/v1/chat/completions", {"messages": [{"role": "user", "content": WAL}], "max_tokens": 384, "speculative.n_max": 3, **NT})["timings"]
    row["decode"] = round(t["predicted_per_second"], 2); row["thermal_end"] = power.thermal_level()
finally:
    srv.terminate(); srv.wait(60)
print(json.dumps(row), flush=True)
