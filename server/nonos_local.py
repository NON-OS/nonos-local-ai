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

import os
import shutil
import threading
import time
import signal
import sys
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: F401  kept as names of this module
from pathlib import Path

# Started with python -I, which leaves the script's folder off sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import config        # noqa: E402  settings, paths, the optional receipt and vault modules
import safety        # noqa: E402  approval, taint, URL checks, redaction, fences
import tor           # noqa: E402  Tor proxy, control port, the one fetch path
import sandbox       # noqa: E402  work folders, path checks, the seatbelt profile
import tools         # noqa: E402  the agent's tools
import leaktest      # noqa: E402  POST /api/tor/leaktest
import backend       # noqa: E402  the one model process
import signing       # noqa: E402  receipts and model fingerprints
import chats         # noqa: E402  the encrypted chat history
import prompts       # noqa: E402  system prompts and tool schemas
import agent         # noqa: E402  the agent loop
import v1            # noqa: E402  the OpenAI-compatible /v1 door
import chat_routes   # noqa: E402  /api/chat and /api/council
import http_api      # noqa: E402  the request handler
from backend import BACKEND                                    # noqa: E402
from config import HOME, HOST, MODELS, PORT, SANDBOX, log      # noqa: E402
from http_api import Handler                                   # noqa: E402
from signing import FINGERPRINTS, SIGNER, model_dir            # noqa: E402

PARTS = (config, safety, tor, sandbox, tools, leaktest, backend, signing, chats,
         prompts, agent, v1, chat_routes, http_api)

# Everything the parts define stays reachable as nonos_local.<name>, as it was
# when this was one file. The shared objects (BACKEND, AGENT, TOR, ...) are the
# same instances, not copies.
for _part in PARTS:
    globals().update({k: v for k, v in vars(_part).items() if not k.startswith("__")})
del _part


class _Shared(types.ModuleType):
    """Setting a name on this module (mock.patch.object(nl, "HOME", ...) in the
    tests) sets it in every part that uses it too, so the code sees the change
    just as it did when everything lived in one file."""

    def __setattr__(self, name, value):
        for part in PARTS:
            if name in vars(part):
                setattr(part, name, value)
        super().__setattr__(name, value)


if __name__ in sys.modules:
    sys.modules[__name__].__class__ = _Shared


def prune_checkpoints(folder: Path, days: int) -> None:
    """Undo history older than `days` is copies of old files nobody will undo to. Remove it."""
    if not folder.is_dir():
        return
    cutoff = time.time() - days * 86400
    for d in folder.glob("*.git"):
        if d.stat().st_mtime < cutoff:
            shutil.rmtree(d, ignore_errors=True)


def battery_watch() -> None:
    """On battery, a loaded model that nobody uses only costs memory and standby power.
    Free it after the profile's idle minutes; the next question loads it again."""
    import power
    while True:
        time.sleep(60)
        try:
            idle_min = power.cached_status()["idle_unload_min"]
            busy = any(not j["done"] for j in agent.AGENT.jobs.values())
            idle = time.time() - getattr(BACKEND, "last_used", time.time())
            if idle_min and not busy and BACKEND.model and BACKEND.state == "ready" and idle > idle_min * 60:
                log(f"on battery and idle {int(idle // 60)} min: freeing {BACKEND.model}")
                BACKEND.stop()
        except Exception as e:
            log(f"battery watch: {e}")


def main() -> None:
    SANDBOX.mkdir(parents=True, exist_ok=True)
    for private in ("dashboard.log", "backend.log", "checkpoints", "receipts"):
        if (HOME / private).exists():
            os.chmod(HOME / private, 0o700 if (HOME / private).is_dir() else 0o600)
    prune_checkpoints(HOME / "checkpoints", days=14)
    threading.Thread(target=battery_watch, daemon=True).start()
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.daemon_threads = True
    log(f"NONOS Local on http://{HOST}:{PORT}  (models in {HOME}, sandbox {SANDBOX})")
    if FINGERPRINTS:
        FINGERPRINTS.warm([model_dir(k) for k in MODELS])   # hash the weights once, in the background
        log(f"receipts on, device key {SIGNER.pub_hex[:16]}…")
    else:
        log("receipts off: pip install cryptography to sign answers")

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
