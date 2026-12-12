"""Tor: the SOCKS proxy, per-job circuit isolation, the control port, and the
one fetch path every web read goes through."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import subprocess
import tempfile
import time
import urllib.parse
from pathlib import Path

from config import TOR_CONTROL_PORT, TOR_PROXY, tor_only
from safety import FetchRefused, url_host_refusal


def _tor_endpoint() -> tuple[str, int]:
    """Host and port of the Tor SOCKS proxy named by TOR_PROXY."""
    u = urllib.parse.urlsplit(TOR_PROXY)
    return u.hostname or "127.0.0.1", u.port or 9050


def tor_proxy_for(isolation: str) -> str:
    """The SOCKS URL for one isolation group. Tor keeps streams with different
    SOCKS usernames on different circuits (IsolateSOCKSAuth is on by default),
    so every chat request and every agent job gets its own username.
    Always socks5h: the hostname goes to Tor and is resolved at the exit."""
    host, port = _tor_endpoint()
    user = re.sub(r"[^A-Za-z0-9_.-]", "_", isolation)[:64] or "nonos"
    return f"socks5h://{user}:x@{host}:{port}"


class TorControl:
    """Tor's control port (9051), if the user turned it on. Cookie or no-password
    auth only. Everything here is optional: callers treat failure as "unknown"."""

    def __init__(self, port: int | None = None) -> None:
        self.port = port

    def command(self, *cmds: str, timeout: float = 4) -> list[list[str]]:
        port = self.port or TOR_CONTROL_PORT
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
            f = s.makefile("rwb")

            def ask(cmd: str) -> list[str]:
                f.write(cmd.encode() + b"\r\n")
                f.flush()
                lines = []
                while True:
                    raw = f.readline()
                    if not raw:
                        raise RuntimeError("control port closed the connection")
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if len(line) >= 4 and line[3] == "+":      # data block, ends with "."
                        block = [line[4:]]
                        while True:
                            more = f.readline().decode("utf-8", "replace").rstrip("\r\n")
                            if more == ".":
                                break
                            block.append(more)
                        lines.append("\n".join(block))
                        continue
                    lines.append(line[4:] if len(line) >= 4 else line)
                    if len(line) >= 4 and line[3] == " ":
                        if not line.startswith("250"):
                            raise RuntimeError(f"control port: {line[:200]}")
                        return lines

            info = " ".join(ask("PROTOCOLINFO 1"))
            methods = (re.search(r"METHODS=(\S+)", info) or [None, ""])[1].split(",")
            cookie = re.search(r'COOKIEFILE="((?:[^"\\]|\\.)*)"', info)
            if "COOKIE" in methods and cookie:
                ask("AUTHENTICATE " + Path(cookie.group(1)).read_bytes().hex())
            elif "NULL" in methods:
                ask("AUTHENTICATE")
            else:
                raise RuntimeError("control port needs a password or SAFECOOKIE; not supported")
            out = [ask(c) for c in cmds]
            try:
                ask("QUIT")
            except Exception:
                pass
            return out

    def bootstrap(self) -> int | None:
        try:
            (lines,) = self.command("GETINFO status/bootstrap-phase")
            m = re.search(r"PROGRESS=(\d+)", " ".join(lines))
            return int(m.group(1)) if m else None
        except Exception:
            return None

    def country(self, ip: str) -> str | None:
        try:
            (lines,) = self.command(f"GETINFO ip-to-country/{ip}")
            m = re.search(r"ip-to-country/[^=]+=(\w+)", " ".join(lines))
            return m.group(1).upper() if m and m.group(1) not in ("??", "") else None
        except Exception:
            return None

    def newnym(self) -> None:
        self.command("SIGNAL NEWNYM")


class Tor:
    """Tor is a local SOCKS proxy (brew install tor). On or off, checked live."""

    def __init__(self) -> None:
        self.enabled = tor_only() or os.environ.get("NONOS_LOCAL_TOR_ON", "1") == "1"
        self.checked: dict = {"ok": False, "ip": "", "is_tor": False, "at": 0}
        self.control = TorControl()
        self._status_cache: dict = {}

    def running(self) -> bool:
        host, port = _tor_endpoint()
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            return False

    def fetch(self, url: str, timeout: float = 30, isolation: str = "nonos-misc",
              via_tor: bool | None = None) -> bytes:
        """GET through Tor when enabled; refuse to go direct if Tor is down.
        Redirects are followed by hand so every hop is checked against
        url_host_refusal. Through Tor the hostname is never resolved here
        (socks5h); direct mode resolves it once, refuses private addresses
        and pins curl to that address."""
        via_tor = True if tor_only() else (self.enabled if via_tor is None else via_tor)
        if via_tor and not self.running():
            raise RuntimeError("Tor is on but not running (brew services start tor); refusing to go direct")
        for _hop in range(6):
            why = url_host_refusal(url)
            if why:
                raise FetchRefused(why)
            cmd = ["curl", "-sS", "--max-time", str(int(timeout)), "-A", "Mozilla/5.0",
                   "--max-filesize", "4000000", "--proto", "=http,https"]
            if via_tor:
                cmd += ["--proxy", tor_proxy_for(isolation)]
            else:
                cmd += ["--noproxy", "*", *self._pin(url)]
            fd, tmp = tempfile.mkstemp(prefix="nl-fetch-")
            os.close(fd)
            try:
                p = subprocess.run([*cmd, "-o", tmp, "-w", "%{http_code} %{redirect_url}", url],
                                   capture_output=True, timeout=timeout + 5)
                body = Path(tmp).read_bytes()
            finally:
                os.unlink(tmp)
            if p.returncode != 0:
                raise RuntimeError(p.stderr.decode("utf-8", "replace")[:300] or f"curl exit {p.returncode}")
            code, _, nxt = p.stdout.decode("utf-8", "replace").partition(" ")
            if code.startswith("3") and nxt.strip():
                url = nxt.strip()
                continue
            return body
        raise RuntimeError("too many redirects")

    @staticmethod
    def _pin(url: str) -> list[str]:
        """Direct mode only: resolve once, refuse non-public addresses, pin curl to the answer."""
        u = urllib.parse.urlsplit(url)
        port = u.port or (443 if u.scheme == "https" else 80)
        infos = socket.getaddrinfo(u.hostname, port, proto=socket.IPPROTO_TCP)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
            if not ip.is_global:
                raise FetchRefused(f"{u.hostname} resolves to a private address ({ip})")
        ip = infos[0][4][0]
        return ["--resolve", f"{u.hostname}:{port}:{ip}"]

    def check(self) -> dict:
        try:
            data = json.loads(self.fetch("https://check.torproject.org/api/ip", timeout=25, isolation="nonos-check", via_tor=True))
            self.checked = {"ok": True, "ip": data.get("IP", ""), "is_tor": bool(data.get("IsTor")),
                            "at": int(time.time())}
        except Exception as e:
            self.checked = {"ok": False, "ip": "", "is_tor": False, "error": str(e)[:200],
                            "at": int(time.time())}
        return self.checked

    def status(self) -> dict:
        return {"enabled": self.enabled or tor_only(), "tor_only": tor_only(), "running": self.running(),
                "proxy": TOR_PROXY, **self.checked}

    def full_status(self, max_age: float = 60) -> dict:
        """GET /api/tor/status. The exit check always goes through Tor (never
        direct) and is cached for max_age seconds."""
        daemon = self.running()
        c = self._status_cache
        if not c or time.time() - c.get("checked_at", 0) > max_age:
            c = {"exit_ip": None, "exit_country": None, "is_tor": False, "checked_at": int(time.time()), "error": None}
            if daemon:
                try:
                    data = json.loads(self.fetch("https://check.torproject.org/api/ip", timeout=25,
                                                 isolation="nonos-status", via_tor=True))
                    c["exit_ip"], c["is_tor"] = data.get("IP") or None, bool(data.get("IsTor"))
                    if c["exit_ip"]:
                        c["exit_country"] = self.control.country(c["exit_ip"])
                except Exception as e:
                    c["error"] = str(e)[:200]
            else:
                c["error"] = "Tor is not running"
            self._status_cache = c
        boot = self.control.bootstrap() if daemon else None
        return {"daemon": daemon, "enabled": self.enabled, "proxy": TOR_PROXY,
                "bootstrap": boot, "control_port": boot is not None, "isolation": True, **c}

    def newnym(self) -> dict:
        """New identity, only when the user presses the button. Never called automatically."""
        try:
            self.control.newnym()
        except Exception as e:
            return {"ok": False, "error": f"control port not reachable or refused: {str(e)[:200]}"}
        self._status_cache = {}
        return {"ok": True}


TOR = Tor()
