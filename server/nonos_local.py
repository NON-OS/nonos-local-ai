#!/usr/bin/env python3
"""NONOS Local: a private AI dashboard for one Mac.

One process serves the dashboard on 127.0.0.1, starts and stops one model
backend at a time (24 GB holds one big model, not two), streams chat, runs a
draft-and-review "council" across two models, and drives an agent that works
inside a sandbox folder with tools you can watch, approve and stop.

Standard library only. Nothing here talks to the internet except the agent's
web tool and the Tor check, and both go through Tor when Tor is on.
"""

from __future__ import annotations

import glob
import json
import os
import re
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("NONOS_LOCAL_HOME", Path.home() / "local-ai"))
WEB = ROOT / "web"
MODELS = json.loads((ROOT / "server" / "models.json").read_text())
HOST = "127.0.0.1"
PORT = int(os.environ.get("NONOS_LOCAL_PORT", "7777"))
BACKEND_PORT = int(os.environ.get("NONOS_LOCAL_BACKEND_PORT", "8801"))
SANDBOX = Path(os.environ.get("NONOS_LOCAL_SANDBOX", HOME / "workspace")).resolve()
TOR_PROXY = os.environ.get("NONOS_LOCAL_TOR", "socks5h://127.0.0.1:9050")

# Paths and commands the agent may never touch, whatever the model asks for.
# Add your own with NONOS_LOCAL_PROTECT="/path/one:/path/two".
FORBIDDEN_PATHS = [Path.home() / p for p in (
    ".ssh", ".gnupg", ".aws", ".config/gh", ".netrc", "Library/Keychains",
    "Library/Application Support/Google/Chrome", "Library/Application Support/Firefox",
    "Library/Messages", "Library/Mail",
)] + [Path(os.path.expanduser(p)) for p in os.environ.get("NONOS_LOCAL_PROTECT", "").split(":") if p]
FORBIDDEN_CMD = re.compile(
    r"\b(sudo|su|doas|bputil|csrutil|nvram|kmutil|diskutil|launchctl|security|"
    r"osascript|shutdown|reboot|mkfs|dd)\b|rm\s+-[a-z]*r[a-z]*f?\s+(/|~|\$HOME)(\s|$)|"
    r"curl[^|]*\|\s*(ba|z)?sh|wget[^|]*\|\s*(ba|z)?sh|\.keys|\.seed|\.pem|id_rsa|id_ed25519"
)


def log(msg: str) -> None:
    print(time.strftime("[%H:%M:%S] ") + msg, flush=True)


# ---------------------------------------------------------------- backend


class Backend:
    """The one model process. Loading another stops this one first."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.model: str | None = None
        self.state = "idle"  # idle, loading, ready, error
        self.error = ""
        self.last_tok_s = 0.0

    def command(self, key: str) -> list[str]:
        m = MODELS[key]
        path = HOME / m["path"]
        port = str(BACKEND_PORT)
        if m["kind"] == "lamq":
            return [str(HOME / "venv/bin/lamq"), "serve", str(path), "--host", HOST,
                    "--port", port, "--model-id", key]
        if m["kind"] == "llama":
            ggufs = sorted(glob.glob(str(path / "*.gguf")))
            if not ggufs:
                raise FileNotFoundError(f"no .gguf in {path}")
            return ["llama-server", "-m", ggufs[0], "-ngl", "99", "-c", "32768",
                    "--host", HOST, "--port", port, "--alias", key, "--no-webui"]
        if m["kind"] == "mlx":
            return [str(HOME / "venv/bin/mlx_lm.server"), "--model", str(path),
                    "--host", HOST, "--port", port]
        raise ValueError(f"unknown kind {m['kind']}")

    def request_model(self, key: str) -> str:
        # mlx_lm.server reads a request's model name as a Hugging Face id.
        return "default_model" if MODELS[key]["kind"] == "mlx" else key

    def alive(self) -> bool:
        try:
            with urllib.request.urlopen(f"http://{HOST}:{BACKEND_PORT}/v1/models", timeout=2):
                return True
        except Exception:
            return False

    def stop(self) -> None:
        with self.lock:
            self._stop_locked()

    def _stop_locked(self) -> None:
        if self.proc and self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc, self.model, self.state = None, None, "idle"

    def ensure(self, key: str, timeout: float = 600) -> None:
        """Make `key` the loaded model, waiting until it answers."""
        if key not in MODELS:
            raise ValueError(f"unknown model {key}")
        with self.lock:
            if self.model == key and self.state == "ready" and self.proc and self.proc.poll() is None:
                return
            self._stop_locked()
            self.state, self.model, self.error = "loading", key, ""
            logf = open(HOME / "backend.log", "ab")
            self.proc = subprocess.Popen(self.command(key), stdout=logf, stderr=logf,
                                         start_new_session=True, cwd=str(HOME))
            log(f"loading {key} (pid {self.proc.pid})")
            t0 = time.time()
            while time.time() - t0 < timeout:
                if self.proc.poll() is not None:
                    self.state, self.error = "error", f"{key} exited with {self.proc.returncode}; see backend.log"
                    raise RuntimeError(self.error)
                if self.alive():
                    self.state = "ready"
                    log(f"{key} ready in {time.time() - t0:.0f} s")
                    return
                time.sleep(1)
            self.state, self.error = "error", f"{key} did not answer in {timeout:.0f} s"
            raise RuntimeError(self.error)

    def rss_gb(self) -> float:
        if not self.proc or self.proc.poll() is not None:
            return 0.0
        try:
            out = subprocess.run(["ps", "-o", "rss=", "-g", str(self.proc.pid)],
                                 capture_output=True, text=True, timeout=3).stdout
            return sum(int(x) for x in out.split()) / 1048576
        except Exception:
            return 0.0

    def stream(self, key: str, messages: list[dict], max_tokens: int = 4096,
               temperature: float = 0.6, stop_flag: threading.Event | None = None):
        """Yield ("text"|"think", piece) from the loaded model, streaming."""
        self.ensure(key)
        body = json.dumps({"model": self.request_model(key), "messages": messages,
                           "max_tokens": max_tokens, "temperature": temperature,
                           "stream": True}).encode()
        req = urllib.request.Request(f"http://{HOST}:{BACKEND_PORT}/v1/chat/completions",
                                     data=body, headers={"content-type": "application/json"})
        t0, n = time.time(), 0
        with urllib.request.urlopen(req, timeout=1800) as r:
            for raw in r:
                if stop_flag is not None and stop_flag.is_set():
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    delta = json.loads(data)["choices"][0].get("delta", {})
                except (ValueError, KeyError, IndexError):
                    continue
                think = delta.get("reasoning_content") or delta.get("reasoning")
                if think:
                    n += 1
                    yield "think", think
                if delta.get("content"):
                    n += 1
                    yield "text", delta["content"]
        dt = time.time() - t0
        if n and dt > 0:
            self.last_tok_s = n / dt

    def complete(self, key: str, messages: list[dict], **kw) -> str:
        return "".join(p for kind, p in self.stream(key, messages, **kw) if kind == "text")


BACKEND = Backend()


# ---------------------------------------------------------------- system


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


class Tor:
    """Tor is a local SOCKS proxy (brew install tor). On or off, checked live."""

    def __init__(self) -> None:
        self.enabled = os.environ.get("NONOS_LOCAL_TOR_ON", "1") == "1"
        self.checked: dict = {"ok": False, "ip": "", "is_tor": False, "at": 0}

    def running(self) -> bool:
        import socket
        host, port = TOR_PROXY.split("//")[1].split(":")
        try:
            with socket.create_connection((host, int(port)), timeout=1):
                return True
        except OSError:
            return False

    def fetch(self, url: str, timeout: float = 30) -> bytes:
        """GET through Tor when enabled; refuse to go direct if Tor is down."""
        if self.enabled:
            if not self.running():
                raise RuntimeError("Tor is on but not running (brew services start tor); refusing to go direct")
            cmd = ["curl", "-sS", "-L", "--max-time", str(int(timeout)), "--proxy", TOR_PROXY,
                   "-A", "Mozilla/5.0", "--max-filesize", "4000000", url]
        else:
            cmd = ["curl", "-sS", "-L", "--max-time", str(int(timeout)),
                   "-A", "Mozilla/5.0", "--max-filesize", "4000000", url]
        p = subprocess.run(cmd, capture_output=True, timeout=timeout + 5)
        if p.returncode != 0:
            raise RuntimeError(p.stderr.decode("utf-8", "replace")[:300] or f"curl exit {p.returncode}")
        return p.stdout

    def check(self) -> dict:
        try:
            data = json.loads(self.fetch("https://check.torproject.org/api/ip", timeout=25))
            self.checked = {"ok": True, "ip": data.get("IP", ""), "is_tor": bool(data.get("IsTor")),
                            "at": int(time.time())}
        except Exception as e:
            self.checked = {"ok": False, "ip": "", "is_tor": False, "error": str(e)[:200],
                            "at": int(time.time())}
        return self.checked

    def status(self) -> dict:
        return {"enabled": self.enabled, "running": self.running(), "proxy": TOR_PROXY, **self.checked}


TOR = Tor()


# ---------------------------------------------------------------- agent


def inside_sandbox(p: str) -> Path:
    path = (SANDBOX / p).resolve() if not os.path.isabs(p) else Path(p).resolve()
    if path != SANDBOX and SANDBOX not in path.parents:
        raise PermissionError(f"{p} is outside the sandbox {SANDBOX}")
    for bad in FORBIDDEN_PATHS:
        if path == bad or bad in path.parents:
            raise PermissionError(f"{p} is a protected path")
    return path


def seatbelt_profile() -> str:
    """macOS kernel sandbox for agent commands: writes only inside the sandbox
    (plus temp dirs compilers need), and no reads of keys or private folders."""
    def q(p) -> str:
        return '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'
    tmp = [Path("/private/tmp"), Path("/private/var/folders"), Path("/dev")]
    writable = " ".join(f"(subpath {q(p)})" for p in [SANDBOX, *tmp])
    private = " ".join(f"(subpath {q(p.resolve() if p.exists() else p)})" for p in FORBIDDEN_PATHS)
    return ("(version 1)\n(allow default)\n"
            f"(deny file-write* (require-not (require-any {writable})))\n"
            f"(deny file-read* {private})\n")


def strip_html(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|svg).*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    return re.sub(r"\s+", " ", text).strip()


def run_tool(name: str, args: dict) -> str:
    if name == "list_dir":
        path = inside_sandbox(args.get("path", "."))
        items = sorted(path.iterdir())[:300]
        return "\n".join(("d " if i.is_dir() else "f ") + str(i.relative_to(SANDBOX)) for i in items) or "(empty)"
    if name == "read_file":
        path = inside_sandbox(args["path"])
        data = path.read_text(errors="replace")
        return data[:60000] + ("\n[truncated]" if len(data) > 60000 else "")
    if name == "write_file":
        path = inside_sandbox(args["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(args.get("content", ""))
        return f"wrote {len(args.get('content', ''))} bytes to {path.relative_to(SANDBOX)}"
    if name == "search":
        pattern = args["pattern"]
        p = subprocess.run(["grep", "-rnI", "--max-count=5", "-e", pattern, "."], cwd=SANDBOX,
                           capture_output=True, text=True, timeout=30)
        return p.stdout[:20000] or "(no matches)"
    if name == "run":
        cmd = args["command"]
        if FORBIDDEN_CMD.search(cmd):
            raise PermissionError("command refused by the safety filter")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(SANDBOX),
               "LANG": "en_US.UTF-8", "TERM": "dumb"}
        p = subprocess.run(["/usr/bin/sandbox-exec", "-p", seatbelt_profile(), "/bin/zsh", "-c", cmd], cwd=SANDBOX, env=env, capture_output=True,
                           text=True, timeout=int(args.get("timeout", 300)))
        out = (p.stdout + ("\n" + p.stderr if p.stderr else ""))[-20000:]
        return f"exit {p.returncode}\n{out}"
    if name == "web_fetch":
        url = args["url"]
        if not re.match(r"^https?://", url):
            raise ValueError("only http(s) URLs")
        return strip_html(TOR.fetch(url).decode("utf-8", "replace"))[:15000]
    raise ValueError(f"unknown tool {name}")


AGENT_SYSTEM = """You are an autonomous agent on the user's Mac. You work only inside the sandbox folder {sandbox}.

To use a tool, reply with ONE fenced block and nothing after it:
```tool
{{"tool": "NAME", "args": {{...}}}}
```
Tools:
- list_dir {{"path": "."}}
- read_file {{"path": "file"}}
- write_file {{"path": "file", "content": "full new content"}}
- search {{"pattern": "regex"}}
- run {{"command": "shell command", "timeout": 300}}  (cwd is the sandbox)
- web_fetch {{"url": "https://..."}}  (goes through Tor when Tor is on)

After each tool you get its result. Work step by step: look, change, build or test, check the result.
When the task is done, reply with a short report and NO tool block. Never ask for sudo, keys or paths outside the sandbox."""

TOOL_RE = re.compile(r"```tool\s*(\{.*?\})\s*```", re.S)
NEEDS_APPROVAL = {"run", "write_file", "web_fetch"}


class Agent:
    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}

    def start(self, task: str, model: str, auto: bool, max_steps: int = 30) -> str:
        jid = uuid.uuid4().hex[:12]
        job = {"id": jid, "task": task, "model": model, "auto": auto, "events": [], "done": False,
               "stop": threading.Event(), "approvals": {}, "cond": threading.Condition()}
        self.jobs[jid] = job
        threading.Thread(target=self._run, args=(job, max_steps), daemon=True).start()
        return jid

    def emit(self, job: dict, kind: str, **data) -> None:
        with job["cond"]:
            job["events"].append({"kind": kind, "t": time.time(), **data})
            job["cond"].notify_all()

    def approve(self, jid: str, aid: str, ok: bool) -> None:
        job = self.jobs[jid]
        with job["cond"]:
            job["approvals"][aid] = ok
            job["cond"].notify_all()

    def _wait_approval(self, job: dict, aid: str) -> bool:
        with job["cond"]:
            while aid not in job["approvals"] and not job["stop"].is_set():
                job["cond"].wait(timeout=1)
            return job["approvals"].get(aid, False)

    def _run(self, job: dict, max_steps: int) -> None:
        SANDBOX.mkdir(parents=True, exist_ok=True)
        msgs = [{"role": "system", "content": AGENT_SYSTEM.format(sandbox=SANDBOX)},
                {"role": "user", "content": job["task"]}]
        try:
            for step in range(1, max_steps + 1):
                if job["stop"].is_set():
                    self.emit(job, "stopped")
                    break
                self.emit(job, "step", n=step)
                reply = ""
                for kind, piece in BACKEND.stream(job["model"], msgs, max_tokens=4096,
                                                  temperature=0.2, stop_flag=job["stop"]):
                    if kind == "text":
                        reply += piece
                    self.emit(job, "token", part=kind, text=piece)
                msgs.append({"role": "assistant", "content": reply})
                m = TOOL_RE.search(reply)
                if not m:
                    self.emit(job, "final", text=reply)
                    break
                try:
                    call = json.loads(m.group(1))
                    name, args = call["tool"], call.get("args", {})
                except (ValueError, KeyError) as e:
                    msgs.append({"role": "user", "content": f"TOOL ERROR: bad tool block ({e}). Send valid JSON."})
                    continue
                self.emit(job, "tool", name=name, args=args)
                if name in NEEDS_APPROVAL and not job["auto"]:
                    aid = uuid.uuid4().hex[:8]
                    self.emit(job, "approve", id=aid, name=name, args=args)
                    if not self._wait_approval(job, aid):
                        msgs.append({"role": "user", "content": "TOOL RESULT: the user refused this action. Try another way or finish."})
                        self.emit(job, "result", name=name, text="refused by you")
                        continue
                try:
                    result = run_tool(name, args)
                except Exception as e:
                    result = f"ERROR: {e}"
                self.emit(job, "result", name=name, text=result[:4000])
                msgs.append({"role": "user", "content": f"TOOL RESULT ({name}):\n{result}"})
            else:
                self.emit(job, "final", text=f"stopped after {max_steps} steps")
        except Exception as e:
            self.emit(job, "error", text=str(e))
        finally:
            job["done"] = True
            self.emit(job, "done")


AGENT = Agent()


# ---------------------------------------------------------------- council

COUNCIL_REVIEW = """Below is a user request and a first draft written by a fast model.
Check the draft for mistakes, fill gaps, and write the best final answer yourself.
Do not mention the draft or this review; just give the final answer.

REQUEST:
{request}

DRAFT:
{draft}"""


# ---------------------------------------------------------------- http


class Handler(BaseHTTPRequestHandler):
    server_version = "nonos-local"

    def log_message(self, fmt, *a):  # quiet
        pass

    def _local_only(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        origin = self.headers.get("Origin", "")
        if host not in ("127.0.0.1", "localhost"):
            self.send_error(403, "local only")
            return False
        if origin and not re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$", origin):
            self.send_error(403, "cross-origin refused")
            return False
        return True

    def _json(self, obj, code: int = 200) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("content-length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def _sse_start(self) -> None:
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-cache")
        self.end_headers()

    def _sse(self, obj) -> None:
        self.wfile.write(b"data: " + json.dumps(obj).encode() + b"\n\n")
        self.wfile.flush()

    def do_GET(self):
        if not self._local_only():
            return
        path = self.path.split("?")[0]
        if path == "/api/status":
            return self._json({
                "model": BACKEND.model, "state": BACKEND.state, "error": BACKEND.error,
                "model_rss_gb": round(BACKEND.rss_gb(), 1), "tok_s": round(BACKEND.last_tok_s, 1),
                "memory": memory(), "tor": TOR.status(), "sandbox": str(SANDBOX),
            })
        if path == "/api/models":
            out = {}
            for k, m in MODELS.items():
                out[k] = {**m, "installed": (HOME / m["path"]).exists()}
            return self._json(out)
        if path.startswith("/api/agent/events/"):
            return self._agent_events(path.rsplit("/", 1)[1])
        f = (WEB / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        if WEB not in f.parents or not f.is_file():
            return self.send_error(404)
        types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
                 ".svg": "image/svg+xml", ".png": "image/png"}
        body = f.read_bytes()
        self.send_response(200)
        self.send_header("content-type", types.get(f.suffix, "application/octet-stream") + "; charset=utf-8")
        self.send_header("content-security-policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if not self._local_only():
            return
        path = self.path
        try:
            body = self._body()
        except ValueError:
            return self._json({"error": "bad json"}, 400)
        try:
            if path == "/api/load":
                BACKEND.ensure(body["model"])
                return self._json({"ok": True, "model": BACKEND.model})
            if path == "/api/unload":
                BACKEND.stop()
                return self._json({"ok": True})
            if path == "/api/chat":
                return self._chat(body)
            if path == "/api/council":
                return self._council(body)
            if path == "/api/agent/start":
                jid = AGENT.start(body["task"], body.get("model", "qwen4"), bool(body.get("auto")),
                                  int(body.get("max_steps", 30)))
                return self._json({"id": jid})
            if path == "/api/agent/stop":
                AGENT.jobs[body["id"]]["stop"].set()
                return self._json({"ok": True})
            if path == "/api/agent/approve":
                AGENT.approve(body["id"], body["approval"], bool(body.get("ok")))
                return self._json({"ok": True})
            if path == "/api/tor":
                if "enabled" in body:
                    TOR.enabled = bool(body["enabled"])
                if body.get("check"):
                    TOR.check()
                return self._json(TOR.status())
        except Exception as e:
            return self._json({"error": str(e)}, 500)
        self.send_error(404)

    def _chat(self, body: dict) -> None:
        self._sse_start()
        stop = threading.Event()
        try:
            self._sse({"kind": "status", "text": f"loading {body.get('model', 'qwen4')}"})
            BACKEND.ensure(body.get("model", "qwen4"))
            self._sse({"kind": "status", "text": "thinking"})
            for kind, piece in BACKEND.stream(body.get("model", "qwen4"), body["messages"],
                                              max_tokens=int(body.get("max_tokens", 4096)),
                                              temperature=float(body.get("temperature", 0.6)),
                                              stop_flag=stop):
                self._sse({"kind": kind, "text": piece})
            self._sse({"kind": "done", "tok_s": round(BACKEND.last_tok_s, 1)})
        except (BrokenPipeError, ConnectionResetError):
            stop.set()
        except Exception as e:
            try:
                self._sse({"kind": "error", "text": str(e)})
            except OSError:
                pass

    def _council(self, body: dict) -> None:
        """Fast model drafts, strong model reviews and writes the answer."""
        self._sse_start()
        msgs = body["messages"]
        drafter, judge = body.get("drafter", "deepseek"), body.get("judge", "qwen4")
        try:
            self._sse({"kind": "status", "text": f"{drafter} drafting"})
            draft = ""
            for kind, piece in BACKEND.stream(drafter, msgs, max_tokens=2048):
                if kind == "text":
                    draft += piece
                    self._sse({"kind": "draft", "text": piece})
            self._sse({"kind": "status", "text": f"swapping to {judge} for review"})
            request = msgs[-1]["content"]
            review = msgs[:-1] + [{"role": "user", "content": COUNCIL_REVIEW.format(request=request, draft=draft)}]
            for kind, piece in BACKEND.stream(judge, review, max_tokens=4096):
                self._sse({"kind": kind, "text": piece})
            self._sse({"kind": "done", "tok_s": round(BACKEND.last_tok_s, 1)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                self._sse({"kind": "error", "text": str(e)})
            except OSError:
                pass

    def _agent_events(self, jid: str) -> None:
        job = AGENT.jobs.get(jid)
        if not job:
            return self.send_error(404)
        self._sse_start()
        i = 0
        try:
            while True:
                with job["cond"]:
                    while i >= len(job["events"]) and not job["done"]:
                        job["cond"].wait(timeout=15)
                        if i >= len(job["events"]):
                            break
                    batch = job["events"][i:]
                    i = len(job["events"])
                for ev in batch:
                    self._sse(ev)
                if job["done"] and i >= len(job["events"]):
                    break
                if not batch:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def main() -> None:
    SANDBOX.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.daemon_threads = True
    log(f"NONOS Local on http://{HOST}:{PORT}  (models in {HOME}, sandbox {SANDBOX})")

    def shutdown(*_):
        # Never wait on the backend lock here: this runs on the serving thread,
        # and a model may be loading under that lock.
        proc = BACKEND.proc
        if proc and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        os._exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    srv.serve_forever()


if __name__ == "__main__":
    main()
