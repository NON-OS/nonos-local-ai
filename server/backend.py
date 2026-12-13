"""The one model process (llama-server, mlx or lamq) and the Mac's memory use."""

from __future__ import annotations

import glob
import json
import re
import os
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from engine import engine_binary, moe_cache_mib, warm_up
from sysinfo import footprint_gb, memory, other_model_servers  # noqa: F401  memory is re-exported
from config import BACKEND_PORT, HOME, HOST, MODELS, log, receipt



class ContextOverflow(RuntimeError):
    """The request is longer than the model's context. The model is fine: trim the conversation and ask again."""

    def __init__(self, msg: str, n_prompt: int = 0, n_ctx: int = 0):
        super().__init__(msg)
        self.n_prompt, self.n_ctx = n_prompt, n_ctx


def context_overflow(err) -> ContextOverflow | None:
    """llama-server's refusal of an over-long request, as {"type": "exceed_context_size_error", ...} or its message."""
    if not isinstance(err, dict):
        err = {"message": str(err)}
    msg = str(err.get("message", ""))
    if err.get("type") != "exceed_context_size_error" and "exceeds the available context size" not in msg:
        return None
    nums = [int(x) for x in re.findall(r"\((\d+) tokens\)", msg)]
    n_prompt = int(err.get("n_prompt_tokens") or (nums[0] if nums else 0))
    n_ctx = int(err.get("n_ctx") or (nums[1] if len(nums) > 1 else 0))
    return ContextOverflow(msg, n_prompt, n_ctx)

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
            ggufs = [str(path / m["file"])] if m.get("file") else sorted(glob.glob(str(path / "*.gguf")))
            if not ggufs or not Path(ggufs[0]).exists():
                raise FileNotFoundError(f"no .gguf in {path}")
            # split models: shard 1 opens the rest; extra flags (lazy SSD reads) come from models.json
            args = [a.replace("{model}", str(path)) for a in m.get("args", ["-c", "32768"])]
            if "-c" not in args:
                args = [*args, "-c", "32768"]
            if m.get("moe_cache"):
                args = [*args, "--moe-cache-mib", str(moe_cache_mib(m["moe_cache"]))]
            return [engine_binary(m), "-m", ggufs[0], "-ngl", "99", *args,
                    "--host", HOST, "--port", port, "--alias", key, "--no-webui"]
        if m["kind"] == "mlx":
            return [str(HOME / "venv/bin/mlx_lm.server"), "--model", str(path),
                    "--host", HOST, "--port", port]
        raise ValueError(f"unknown kind {m['kind']}")

    def request_model(self, key: str) -> str:
        # mlx_lm.server reads a request's model name as a Hugging Face id.
        return "default_model" if MODELS[key]["kind"] == "mlx" else key

    def alive(self) -> bool:
        """True when the backend answers and has finished loading (llama-server says 503 while it loads)."""
        for path in ("/health", "/v1/models"):
            try:
                with urllib.request.urlopen(f"http://{HOST}:{BACKEND_PORT}{path}", timeout=2):
                    return True
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    return False
            except Exception:
                return False
        return False

    @staticmethod
    def _port_busy() -> bool:
        with socket.socket() as sk:
            sk.settimeout(0.5)
            return sk.connect_ex((HOST, BACKEND_PORT)) == 0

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
        self.last_used = time.time()
        with self.lock:
            if self.model == key and self.state == "ready" and self.proc and self.proc.poll() is None:
                return
            self._stop_locked()
            other = other_model_servers(BACKEND_PORT)
            if other:
                self.state, self.error = "error", (
                    f"another model program is running (pid {', '.join(map(str, other))}) and holds the memory "
                    f"{key} needs. Close it, then ask again.")
                raise RuntimeError(self.error)
            # A server from an earlier run can hold the port for a few seconds while it exits.
            # Starting now would fail to bind, and the dying server would look "ready".
            for _ in range(30):
                if not self._port_busy():
                    break
                time.sleep(0.5)
            else:
                self.state, self.error = "error", f"port {BACKEND_PORT} is held by another program"
                raise RuntimeError(self.error)
            self.state, self.model, self.error = "loading", key, ""
            logf = os.fdopen(os.open(HOME / "backend.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "ab")
            # engine models run without Metal residency sets: measured faster (13.4 against 11 tok/s)
            env = {**os.environ, **({"GGML_METAL_NO_RESIDENCY": "1"} if MODELS[key].get("engine") == "nonos" else {})}
            self.proc = subprocess.Popen(self.command(key), stdout=logf, stderr=logf,
                                         start_new_session=True, cwd=str(HOME), env=env)
            log(f"loading {key} (pid {self.proc.pid})")
            t0 = time.time()
            while time.time() - t0 < timeout:
                if self.proc.poll() is not None:
                    self.state, self.error = "error", f"{key} exited with {self.proc.returncode}; see backend.log"
                    raise RuntimeError(self.error)
                if self.alive() and self.proc.poll() is None:
                    if MODELS[key].get("engine") == "nonos":
                        self.state = "warming"
                        log(f"{key} loaded in {time.time() - t0:.0f} s, warmed in {warm_up(BACKEND_PORT, key):.0f} s")
                    self.state = "ready"
                    log(f"{key} ready in {time.time() - t0:.0f} s")
                    return
                time.sleep(1)
            self.state, self.error = "error", f"{key} did not answer in {timeout:.0f} s"
            raise RuntimeError(self.error)

    def rss_gb(self) -> float:
        if not self.proc or self.proc.poll() is not None:
            return 0.0
        gb = footprint_gb(self.proc.pid)
        if gb:
            return gb
        try:
            out = subprocess.run(["ps", "-o", "rss=", "-g", str(self.proc.pid)],
                                 capture_output=True, text=True, timeout=3).stdout
            return sum(int(x) for x in out.split()) / 1048576
        except Exception:
            return 0.0

    def stream(self, key: str, messages: list[dict], *, max_tokens: int = 4096,
               temperature: float = 0.6, stop_flag: threading.Event | None = None,
               think: bool = True, tools: list | None = None, purpose: str = "chat"):
        """Yield ("text"|"think", piece) from the loaded model, streaming.
        think=False asks the model to answer straight away, without a hidden reasoning pass.
        purpose picks the draft from the model's "draft" table: code edits repeat what the model just read,
        so the agent drafts further ahead than chat; a confidence cutoff stops a draft at the first unlikely
        token, since on a model streaming from the SSD every rejected draft token costs its own reads."""
        self.ensure(key)
        req_body = {"model": self.request_model(key), "messages": messages,
                    "max_tokens": max_tokens, "temperature": temperature, "stream": True}
        if tools:
            req_body["tools"] = tools
        draft = MODELS[key].get("draft", {}).get(purpose)
        if draft is not None:   # a length, or {"n": length, "p_min": cutoff}; the engine honours both per request
            n, p_min = (draft, None) if isinstance(draft, int) else (draft.get("n"), draft.get("p_min"))
            if n:
                req_body["speculative.n_max"] = n
            if p_min is not None:
                req_body["speculative.p_min"] = p_min
        if not think:
            if MODELS[key]["kind"] == "lamq":
                req_body["reasoning_effort"] = "none"
            else:
                req_body["chat_template_kwargs"] = {"enable_thinking": False}
        body = json.dumps(req_body).encode()
        req = urllib.request.Request(f"http://{HOST}:{BACKEND_PORT}/v1/chat/completions",
                                     data=body, headers={"content-type": "application/json"})
        t0, n, measured = time.time(), 0, 0.0
        self.last_net = None
        calls: dict[int, dict] = {}
        try:
            resp = urllib.request.urlopen(req, timeout=1800)
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read().decode("utf-8", "replace")).get("error", {})
            except ValueError:
                err = {}
            if (over := context_overflow(err)) is not None:
                raise over from None
            raise
        with resp as r:
            for raw in r:
                self.last_used = time.time()
                if stop_flag is not None and stop_flag.is_set():
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except ValueError:
                    continue
                if obj.get("error"):
                    self._failed(obj["error"])
                if isinstance(obj.get("timings"), dict) and obj["timings"].get("predicted_per_second"):
                    # llama-server's own count: writing speed, without the time spent reading the prompt
                    measured = obj["timings"]["predicted_per_second"]
                try:
                    delta = obj["choices"][0].get("delta", {})
                except (KeyError, IndexError):
                    continue
                if n == 1 and receipt and self.proc:
                    # evidence for the receipt: the sockets the model process holds mid-answer
                    self.last_net = receipt.sockets_of_group(self.proc.pid)
                think = delta.get("reasoning_content") or delta.get("reasoning")
                if think:
                    n += 1
                    yield "think", think
                if delta.get("content"):
                    n += 1
                    yield "text", delta["content"]
                for tc in delta.get("tool_calls") or []:
                    n += 1
                    c = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "arguments": ""})
                    c["id"] = tc.get("id") or c["id"]
                    fn = tc.get("function") or {}
                    c["name"] += fn.get("name") or ""
                    c["arguments"] += fn.get("arguments") or ""
                    yield "tool_delta", fn.get("arguments") or fn.get("name") or ""
        dt = time.time() - t0
        if measured:
            self.last_tok_s = measured
        elif n and dt > 0:
            self.last_tok_s = n / dt
        if calls:
            yield "tool_calls", [calls[i] for i in sorted(calls)]

    def _failed(self, err) -> None:
        """The model process answered with an error mid-stream, usually out of GPU memory
        because something else holds it. Mark it broken so the next question restarts it,
        and tell the user instead of showing an empty answer."""
        if (over := context_overflow(err)) is not None:
            raise over
        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
        self.state, self.error = "error", f"the model failed: {msg}"
        log(self.error)
        threading.Thread(target=self.stop, daemon=True).start()
        raise RuntimeError(f"{self.error}. Close other heavy apps; the next question restarts the model.")

    def count_tokens(self, key: str, messages: list[dict], tools: list | None = None) -> int | None:
        """The exact prompt length of a chat request: the engine renders its chat template with the tools, then
        tokenizes it. None if the model is not loaded or the engine cannot say."""
        if self.model != key or self.state != "ready":
            return None
        try:
            body = {"messages": messages, **({"tools": tools} if tools else {})}
            req = urllib.request.Request(f"http://{HOST}:{BACKEND_PORT}/apply-template", data=json.dumps(body).encode(),
                                         headers={"content-type": "application/json"})
            prompt = json.load(urllib.request.urlopen(req, timeout=60))["prompt"]
            req = urllib.request.Request(f"http://{HOST}:{BACKEND_PORT}/tokenize", data=json.dumps({"content": prompt}).encode(),
                                         headers={"content-type": "application/json"})
            return len(json.load(urllib.request.urlopen(req, timeout=60))["tokens"])
        except Exception:
            return None

    def complete(self, key: str, messages: list[dict], **kw) -> str:
        return "".join(p for kind, p in self.stream(key, messages, **kw) if kind == "text")


BACKEND = Backend()


# ---------------------------------------------------------------- system
