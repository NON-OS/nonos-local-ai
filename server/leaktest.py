"""The leak test behind POST /api/tor/leaktest: real connection attempts from
inside the agent sandbox, and the Tor exit check."""

from __future__ import annotations

import json
import socket
import subprocess
import tempfile
from pathlib import Path

from sandbox import NET_MODES, seatbelt_profile
from tools import run_env
from tor import TOR


def sandbox_probe(code: str, net: str = "off", timeout: int = 20) -> tuple[int, str]:
    """Run a Python snippet under the same seatbelt profile and environment as
    agent `run` commands. Used by the leak test."""
    folder = Path(tempfile.mkdtemp(prefix="nl-probe-"))
    try:
        p = subprocess.run(["/usr/bin/sandbox-exec", "-p", seatbelt_profile(net, folder), "/usr/bin/python3", "-c", code],
                           cwd=str(folder), env=run_env(net, "nonos-leaktest"), capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()[-300:]
    finally:
        subprocess.run(["rm", "-rf", str(folder)], timeout=20)


_CONNECT = ("import socket,sys\ntry:\n socket.create_connection(({host!r},{port}),timeout=5)\n"
            " print('connected');sys.exit(0)\nexcept Exception as e:\n print(type(e).__name__, e);sys.exit(3)")
_RESOLVE = ("import socket,sys\ntry:\n print(socket.getaddrinfo({name!r},443)[0][4]);sys.exit(0)\n"
            "except Exception as e:\n print(type(e).__name__, e);sys.exit(3)")


def leak_checks(fetch_exit: bool = True) -> list[dict]:
    """POST /api/tor/leaktest. Each check: {"check", "pass", "detail"}."""
    out = []

    def add(check: str, ok: bool, detail: str) -> None:
        out.append({"check": check, "pass": bool(ok), "detail": detail})

    if fetch_exit:
        try:
            data = json.loads(TOR.fetch("https://check.torproject.org/api/ip", timeout=25,
                                        isolation="nonos-leaktest", via_tor=True))
            add("tor_exit", bool(data.get("IsTor")),
                f"Tor exit {data.get('IP', '?')}; the Tor Project {'confirms' if data.get('IsTor') else 'does NOT confirm'} it is a Tor exit")
        except Exception as e:
            add("tor_exit", False, f"could not reach the Tor check page through Tor: {str(e)[:150]}")
    for net in NET_MODES:
        rc, txt = sandbox_probe(_CONNECT.format(host="1.1.1.1", port=443), net)
        add(f"sandbox_direct_blocked_{net}", rc == 3,
            f"agent commands (net={net}) cannot open a direct connection to the internet" if rc == 3
            else f"agent command (net={net}) reached 1.1.1.1:443 directly: {txt}")
    lst = socket.socket()
    lst.bind(("127.0.0.1", 0))
    lst.listen(1)
    try:
        port = lst.getsockname()[1]
        rc, txt = sandbox_probe(_CONNECT.format(host="127.0.0.1", port=port))
    finally:
        lst.close()
    add("sandbox_loopback_blocked", rc == 3,
        "agent commands cannot reach other services on this Mac (tested a local port)" if rc == 3
        else f"agent command reached a local port: {txt}")
    rc, txt = sandbox_probe(_RESOLVE.format(name="leaktest.example.com"))
    add("sandbox_dns_blocked", rc == 3,
        "agent commands cannot do DNS lookups, so names do not leak to your resolver" if rc == 3
        else f"agent command resolved a name directly: {txt}")
    return out
