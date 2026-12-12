"""The OpenAI-compatible /v1 door, so other apps on this Mac can use the local models."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from agent import AGENT
from backend import BACKEND
from config import BACKEND_PORT, HOME, HOST, MODELS


def pick_model(asked: str | None) -> str:
    """The model an outside app gets. A known name loads that model; anything else
    (an app's own default like "gpt-4o") gets the loaded model, or the first installed one.
    A running agent keeps its model: swapping under it would break the task."""
    installed = [k for k, m in MODELS.items() if (HOME / m["path"]).exists()]
    busy = {j["model"] for j in AGENT.jobs.values() if not j["done"]}
    if asked in installed:
        if busy and asked not in busy:
            raise PermissionError(f"an agent task is running on {next(iter(busy))}; ask for that model or wait")
        return asked
    if BACKEND.model in installed:
        return BACKEND.model
    if not installed:
        raise FileNotFoundError("no model installed; run scripts/setup.sh")
    return installed[0]


def v1_models() -> dict:
    return {"object": "list", "data": [
        {"id": k, "object": "model", "owned_by": "nonos-local", "created": 0}
        for k, m in MODELS.items() if (HOME / m["path"]).exists()]}


class V1Routes:
    """The /v1 part of the dashboard's request handler."""

    def _v1_proxy(self, path: str, body: dict) -> None:
        """Forward an OpenAI-style request to the model, loading it first if needed.
        The answer streams back unchanged, so any OpenAI client works."""
        try:
            key = pick_model(body.get("model"))
            BACKEND.ensure(key)
        except PermissionError as e:
            return self._json({"error": {"message": str(e), "type": "model_busy"}}, 409)
        except Exception as e:
            return self._json({"error": {"message": str(e), "type": "backend"}}, 503)
        body["model"] = BACKEND.request_model(key)
        req = urllib.request.Request(f"http://{HOST}:{BACKEND_PORT}{path}", data=json.dumps(body).encode(),
                                     headers={"content-type": "application/json"})
        try:
            r = urllib.request.urlopen(req, timeout=1800)
        except urllib.error.HTTPError as e:
            data = e.read()
            self.send_response(e.code)
            self.send_header("content-type", e.headers.get("content-type", "application/json"))
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        with r:
            self.send_response(r.status)
            self.send_header("content-type", r.headers.get("content-type", "application/json"))
            self.send_header("cache-control", "no-cache")
            self.send_header("x-nonos-model", key)
            if not body.get("stream"):
                data = r.read()
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_header("connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                while chunk := r.read1(65536):
                    BACKEND.last_used = time.time()
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass  # the client hung up; closing r stops the generation
