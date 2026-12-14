"""The dashboard's HTTP handler: local-only checks, the JSON API, the web UI
files, and the agent's event stream."""

from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler

from agent import AGENT
from backend import BACKEND, memory
from chat_routes import ChatRoutes
import chats
import power
from chats import chat_vault
from config import DEFAULT_MODEL, HOME, MODELS, SANDBOX, WEB, receipt, TOR_ONLY_FILE, tor_only
from leaktest import leak_checks
from sandbox import NET_MODES
from signing import SIGNER
from tor import TOR
from v1 import V1Routes, v1_models


def set_tor_only(on: bool) -> None:
    if on:
        TOR_ONLY_FILE.write_text("Everything NØNOS LOCAL sends goes through Tor. Delete this file to allow direct.\n")
        TOR.enabled = True
    else:
        TOR_ONLY_FILE.unlink(missing_ok=True)


class Handler(ChatRoutes, V1Routes, BaseHTTPRequestHandler):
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
        if path in ("/v1/models", "/v1/models/"):
            return self._json(v1_models())
        if path == "/api/status":
            return self._json({
                "model": BACKEND.model, "state": BACKEND.state, "error": BACKEND.error,
                "model_rss_gb": round(BACKEND.rss_gb(), 1), "tok_s": round(BACKEND.last_tok_s, 1),
                "memory": memory(), "tor": TOR.status(), "sandbox": str(SANDBOX),
                "chats_key": chats.STORE.key_where, "power": power.cached_status(),
            })
        if path == "/api/models":
            out = {}
            for k, m in MODELS.items():
                out[k] = {**m, "installed": (HOME / m["path"]).exists()}
            return self._json(out)
        if path.startswith("/api/receipt/"):
            r = SIGNER.load(path.rsplit("/", 1)[1]) if SIGNER else None
            if not r:
                return self.send_error(404)
            if self.path.endswith("?check=1"):
                rows = receipt.verify(r, HOME / "models")
                return self._json({"id": r["id"], "valid": all(p for _, p, _ in rows),
                                   "checks": [{"check": c, "pass": p, "detail": d} for c, p, d in rows]})
            return self._json(r)
        if path == "/api/tor/status":
            return self._json(TOR.full_status())
        if path == "/api/chats":
            return self._json({"chats": chat_vault().list()})
        if path.startswith("/api/chats/"):
            try:
                return self._json(chat_vault().get(path.rsplit("/", 1)[1]))
            except (ValueError, FileNotFoundError):
                return self.send_error(404)
        if path == "/api/setup":
            try:
                import setup_plan
                return self._json(setup_plan.plan_json())
            except Exception as e:  # detection is best effort; the UI falls back to the CLI hint
                return self._json({"error": str(e)})
        if path == "/api/agent/current":
            return self._json(AGENT.current())
        if path.startswith("/api/agent/events/"):
            return self._agent_events(path.rsplit("/", 1)[1])
        f = (WEB / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        if WEB not in f.parents or not f.is_file():
            return self.send_error(404)
        types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
                 ".svg": "image/svg+xml", ".png": "image/png", ".ttf": "font/ttf", ".txt": "text/plain"}
        body = f.read_bytes()
        self.send_response(200)
        self.send_header("content-type", types.get(f.suffix, "application/octet-stream") + "; charset=utf-8")
        self.send_header("cache-control", "no-cache")  # an update shows on the next reload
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
        if path in ("/v1/chat/completions", "/v1/completions", "/v1/embeddings"):
            return self._v1_proxy(path, body)
        try:
            if path == "/api/load":
                BACKEND.ensure(body["model"])
                return self._json({"ok": True, "model": BACKEND.model})
            if path == "/api/unload":
                BACKEND.stop()
                return self._json({"ok": True})
            if path == "/api/chats/save":
                return self._json(chat_vault().save(body["messages"], body.get("id"), body.get("title")))
            if path == "/api/chats/rename":
                chat_vault().rename(body["id"], str(body.get("title", "")))
                return self._json({"ok": True})
            if path == "/api/chats/delete":
                chat_vault().delete(body["id"])
                return self._json({"ok": True})
            if path == "/api/chat":
                return self._chat(body)
            if path == "/api/council":
                return self._council(body)
            if path == "/api/agent/start":
                net = str(body.get("net", "off"))
                if net not in NET_MODES:
                    return self._json({"error": f"net must be one of {list(NET_MODES)}"}, 400)
                jid = AGENT.start(body["task"], body.get("model", DEFAULT_MODEL), auto=bool(body.get("auto")),
                                  max_steps=int(body.get("max_steps", 60)), folder=body.get("folder", "").strip(),
                                  net=net, follow=str(body.get("follow", "")), brain=str(body.get("brain", "")))
                return self._json({"id": jid, "folder": str(AGENT.jobs[jid]["root"])})
            if path == "/api/agent/undo":
                return self._json({"ok": True, "text": AGENT.undo(body["id"])})
            if path == "/api/agent/stop":
                AGENT.jobs[body["id"]]["stop"].set()
                return self._json({"ok": True})
            if path == "/api/agent/say":
                try:
                    AGENT.say(body["id"], str(body.get("text", "")))
                except (KeyError, ValueError) as e:
                    return self._json({"error": str(e) if isinstance(e, ValueError) else "no such job"})
                return self._json({"ok": True})
            if path == "/api/agent/approve":
                AGENT.approve(body["id"], body["approval"], bool(body.get("ok")))
                return self._json({"ok": True})
            if path == "/api/tor/leaktest":
                checks = leak_checks()
                return self._json({"pass": all(c["pass"] for c in checks), "checks": checks})
            if path == "/api/tor/newnym":
                return self._json(TOR.newnym())
            if path == "/api/tor":
                if "tor_only" in body:
                    set_tor_only(bool(body["tor_only"]))
                if "enabled" in body:
                    if not body["enabled"] and tor_only():
                        return self._json({"error": "Tor only is on: turn it off first to allow direct connections"}, 409)
                    TOR.enabled = bool(body["enabled"])
                if body.get("check"):
                    TOR.check()
                return self._json(TOR.status())
        except Exception as e:
            return self._json({"error": str(e)}, 500)
        self.send_error(404)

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
