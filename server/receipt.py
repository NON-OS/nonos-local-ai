"""Signed receipts: proof of what the local AI did.

A receipt records which exact model answered (hash of every weight file), what it read
(URL, hash of the bytes, route), what the agent ran and who approved it, which sandbox
profile fenced it, and the network sockets the model process held while it answered.
It is signed with an Ed25519 key that lives only on this Mac.

    python server/receipt.py verify RECEIPT.json [--models DIR]
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import subprocess
import sys
import threading
import uuid
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

VERSION = 1


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_text(s: str) -> str:
    return sha256_bytes(s.encode("utf-8"))


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- model fingerprints


def hash_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(8 << 20):
            h.update(chunk)
    return h.hexdigest()


def fingerprint_dir(d: Path, cache: dict | None = None) -> dict:
    """Hash every file of a model. The fingerprint is the sha256 of the sorted
    "sha256  size  relative/path" lines, so one changed byte anywhere changes it."""
    files = sorted(p for p in d.rglob("*") if p.is_file() and not p.name.startswith("."))
    lines = []
    for p in files:
        st = p.stat()
        key = f"{p}|{st.st_size}|{int(st.st_mtime)}"
        digest = (cache or {}).get(key) or hash_file(p)
        if cache is not None:
            cache[key] = digest
        lines.append(f"{digest}  {st.st_size}  {p.relative_to(d)}")
    return {"fingerprint": sha256_text("\n".join(lines)), "files": len(lines),
            "bytes": sum(int(l.split("  ")[1]) for l in lines)}


class Fingerprints:
    """Model hashes, computed once in the background and cached by path, size and mtime."""

    def __init__(self, home: Path) -> None:
        self.path = home / "receipts" / "model-hashes.json"
        self.lock = threading.Lock()
        try:
            self.cache = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.cache = {}
        self.done: dict[str, dict] = {}

    def get(self, model_dir: Path) -> dict:
        with self.lock:
            if str(model_dir) in self.done:
                return self.done[str(model_dir)]
            fp = fingerprint_dir(model_dir, self.cache)
            self.done[str(model_dir)] = fp
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.cache))
            return fp

    def warm(self, dirs: list[Path]) -> None:
        def run():
            for d in dirs:
                if d.exists():
                    try:
                        self.get(d)
                    except OSError:
                        pass
        threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- network evidence


def sockets_of_group(pgid: int) -> dict:
    """Internet sockets held by a process group, from lsof. offline=True when every
    socket is bound to or connected with loopback only."""
    try:
        pids = subprocess.run(["pgrep", "-g", str(pgid)], capture_output=True, text=True, timeout=5).stdout.split()
        if not pids:
            return {"taken": now(), "pids": [], "sockets": [], "offline": None}
        out = subprocess.run(["lsof", "-nP", "-a", "-i", "-p", ",".join(pids)],
                             capture_output=True, text=True, timeout=10).stdout.splitlines()[1:]
    except (OSError, subprocess.SubprocessError):
        return {"taken": now(), "pids": [], "sockets": [], "offline": None}
    socks = []
    for line in out:
        parts = line.split()
        name = " ".join(parts[8:]) if len(parts) > 8 else line
        socks.append(name)
    loop = ("127.0.0.1", "[::1]", "localhost")   # a wildcard listener (*:port) is not offline
    offline = all(all(any(seg.startswith(l) for l in loop) for seg in s.split(" ")[0].split("->")) for s in socks)
    return {"taken": now(), "pids": [int(p) for p in pids], "sockets": socks, "offline": offline}


# ---------------------------------------------------------------- signing


class Signer:
    def __init__(self, home: Path) -> None:
        self.dir = home / "receipts"
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)   # receipts hold questions and answers: this user only
        key_path = self.dir / "device.key"
        if not key_path.exists():
            key = Ed25519PrivateKey.generate()
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
        self.key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        self.pub_hex = self.key.public_key().public_bytes(serialization.Encoding.Raw,
                                                          serialization.PublicFormat.Raw).hex()
        (self.dir / "device.pub").write_text(self.pub_hex + "\n")

    def sign(self, body: dict) -> dict:
        r = {"receipt": VERSION, "id": uuid.uuid4().hex[:16], "created": now(), "device": self.pub_hex, **body}
        r["signature"] = self.key.sign(canonical(r)).hex()
        fd = os.open(self.dir / f"{r['id']}.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(r, indent=1, ensure_ascii=False))
        return r

    def load(self, rid: str) -> dict | None:
        if not rid.isalnum():
            return None
        p = self.dir / f"{rid}.json"
        return json.loads(p.read_text()) if p.exists() else None


# ---------------------------------------------------------------- verification


def verify(r: dict, models_dir: Path | None = None) -> list[tuple[str, bool, str]]:
    """Returns (check, passed, detail) rows."""
    rows = []
    body = {k: v for k, v in r.items() if k != "signature"}
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(r["device"])).verify(bytes.fromhex(r["signature"]), canonical(body))
        rows.append(("signature", True, f"Ed25519 by device {r['device'][:16]}…"))
    except (InvalidSignature, ValueError, KeyError) as e:
        rows.append(("signature", False, f"does not match: {e or 'invalid'}"))
    if "input" in r:
        rows.append(("input hash", sha256_text(r["input"]) == r.get("input_sha256"), r.get("input_sha256", "")[:16]))
    if "output" in r:
        rows.append(("output hash", sha256_text(r["output"]) == r.get("output_sha256"), r.get("output_sha256", "")[:16]))
    net = r.get("inference_network") or {}
    if net:
        rows.append(("model offline", net.get("offline") is True,
                     f"{len(net.get('sockets', []))} sockets, all loopback" if net.get("offline") else str(net.get("sockets"))[:200]))
    m = r.get("model", {})
    if models_dir and m.get("dir"):
        d = models_dir / m["dir"]
        if d.exists():
            fp = fingerprint_dir(d)["fingerprint"]
            rows.append(("model weights", fp == m.get("fingerprint"), f"{fp[:16]}… re-hashed from {d}"))
        else:
            rows.append(("model weights", False, f"{d} not found here"))
    return rows


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] != "verify":
        print(__doc__.strip().splitlines()[-1].strip())
        return 2
    r = json.loads(Path(argv[1]).read_text())
    models = Path(argv[argv.index("--models") + 1]) if "--models" in argv else None
    rows = verify(r, models)
    print(f"receipt {r.get('id')}  {r.get('kind')}  {r.get('created')}")
    print(f"model   {r.get('model', {}).get('name')}  {r.get('model', {}).get('fingerprint', '')[:24]}…")
    for s in r.get("sources", []):
        print(f"read    {s['url']}  sha256 {s['sha256'][:16]}…  via {s['via']}")
    for st in r.get("agent", {}).get("steps", []):
        print(f"step    {st['tool']}  {st['decision']}  out {st.get('output_sha256', '')[:12]}")
    ok = all(p for _, p, _ in rows)
    for name, passed, detail in rows:
        print(f"{'PASS' if passed else 'FAIL'}    {name:14} {detail}")
    print("VALID" if ok else "INVALID")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
