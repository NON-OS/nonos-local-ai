"""Drafting sweep on the NØNOS engine, 180B: tok/s and acceptance per drafter setting, answers hashed."""
import hashlib, json, os, subprocess, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path.home() / "nonos-local-ai/server"))
import power
D = Path(__file__).parent
M = Path.home() / "local-ai/models/qwen38-flash-next-uncensored-iq2xs"
GG = M / "IQ2_XS/Qwen3.8-Flash-Next-GSQ-RCO-abliterated-IQ2_XS-00001-of-00002.gguf"
MTP = M / "mtp-Qwen3.8-Flash-Next-Q4_0.gguf"
DF = Path.home() / "local-ai/models/dflash2/qwen38fn-dflash2-Q8_0.gguf"
BIN = os.environ.get("BIN", str(Path.home() / "local-ai/engine/bin/llama-server"))
PORT = 8096
BASE = ["-m", str(GG), "--cpu-moe", "--lazy-mode", "on", "--jinja", "-c", "8192", "-np", "1", "-ub", "8",
        "--moe-cache-mib", "10240", "--host", "127.0.0.1", "--port", str(PORT), "--no-webui"]
CONFIGS = {
    "mtp3":        ["-md", str(MTP), "--spec-type", "draft-mtp", "--spec-draft-n-max", "3"],
    "mtp3-p50":    ["-md", str(MTP), "--spec-type", "draft-mtp", "--spec-draft-n-max", "3", "--spec-draft-p-min", "0.5"],
    "mtp4-p70":    ["-md", str(MTP), "--spec-type", "draft-mtp", "--spec-draft-n-max", "4", "--spec-draft-p-min", "0.7"],
    "mtp6-p80":    ["-md", str(MTP), "--spec-type", "draft-mtp", "--spec-draft-n-max", "6", "--spec-draft-p-min", "0.8"],
    "dflash2":     ["-md", str(DF), "--spec-type", "draft-dflash2"],
    "dflash2-p50": ["-md", str(DF), "--spec-type", "draft-dflash2", "--spec-draft-p-min", "0.5"],
}
WAL = ("Explain how a write-ahead log keeps a database consistent after a crash. Cover the log record format, "
       "fsync ordering, checkpoints and recovery. Write about 300 words.")
SRC = (Path.home() / "nonos-local-ai/bench/fixtures/edit_file.py.txt").read_text()
TASKS = {"prose": ([{"role": "user", "content": WAL}], 384),
         "edit": ([{"role": "system", "content": "You edit code. Reply with the whole file and nothing else."},
                   {"role": "user", "content": "Rename the method `list` to `entries` everywhere in this file. Return the complete file.\n\n```python\n" + SRC + "```"}], 600)}

def post(body):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=3600))

def main():
    order = sys.argv[1:] or list(CONFIGS)
    out = open(D / "sweep.jsonl", "a")
    for name in order:
        while subprocess.run(["pgrep", "-q", "llama-server"]).returncode == 0:
            time.sleep(5)
        log = open(D / f"{name}.log", "w")
        srv = subprocess.Popen([BIN, *BASE, *CONFIGS[name]], stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(600):
                if srv.poll() is not None: break
                try: urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2); break
                except Exception: time.sleep(1)
            if srv.poll() is not None:
                out.write(json.dumps({"config": name, "error": "server exited"}) + "\n"); out.flush(); continue
            post({"messages": [{"role": "user", "content": "Explain how a lighthouse keeper prepares for a storm."}], "max_tokens": 96,
                  "temperature": 0, "chat_template_kwargs": {"enable_thinking": False}})
            for task, (msgs, n) in TASKS.items():
                for rep in ((1, 2) if task == "prose" else (1,)):
                    th0 = power.thermal_level()
                    r = post({"messages": msgs, "max_tokens": n, "temperature": 0, "seed": 7, "cache_prompt": False,
                              "chat_template_kwargs": {"enable_thinking": False}})
                    t = r["timings"]; text = r["choices"][0]["message"]["content"]
                    row = {"config": name, "task": task, "rep": rep, "tok_s": round(t["predicted_per_second"], 2),
                           "tokens": t["predicted_n"], "draft": t.get("draft_n"), "accepted": t.get("draft_n_accepted"),
                           "sha": hashlib.sha256(text.encode()).hexdigest()[:16], "thermal": [th0, power.thermal_level()]}
                    out.write(json.dumps(row) + "\n"); out.flush(); print(row, flush=True)
        finally:
            srv.terminate(); srv.wait(30)
    print("ALLDONE", flush=True)


if __name__ == "__main__":
    main()
