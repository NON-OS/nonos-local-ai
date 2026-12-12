"""Encrypted chat history.

Each chat is one file in ~/local-ai/chats, sealed with AES-256-GCM. The key is 32 random bytes kept in the
macOS Keychain (service "nonos-local-chats"), so the files are unreadable on their own and other apps need
your permission to get the key. Where there is no Keychain (Linux, CI) the key lives in a 0600 file instead.

Nothing here talks to the network.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import time
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SERVICE, ACCOUNT = "nonos-local-chats", "vault"
ID_RE = re.compile(r"^[a-f0-9]{16}$")


def _keychain_get() -> bytes | None:
    r = subprocess.run(["security", "find-generic-password", "-s", SERVICE, "-a", ACCOUNT, "-w"],
                       capture_output=True, text=True, timeout=20)
    return bytes.fromhex(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None


def _keychain_put(key: bytes) -> bool:
    # `security -i` reads the command from stdin, so the key never appears in the process list.
    cmd = f"add-generic-password -U -s {SERVICE} -a {ACCOUNT} -l \"NØNOS LOCAL chat history\" -w {key.hex()}\n"
    r = subprocess.run(["security", "-i"], input=cmd, capture_output=True, text=True, timeout=20)
    return r.returncode == 0 and _keychain_get() == key


def load_key(home: Path, use_keychain: bool | None = None) -> tuple[bytes, str]:
    """Return (key, where it is kept). Creates the key on first use."""
    if use_keychain is None:
        use_keychain = shutil.which("security") is not None
    if use_keychain:
        key = _keychain_get()
        if key:
            return key, "keychain"
        key = secrets.token_bytes(32)
        if _keychain_put(key):
            return key, "keychain"
    path = home / "chats.key"
    if path.exists():
        return bytes.fromhex(path.read_text().strip()), "file"
    key = secrets.token_bytes(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key.hex())
    return key, "file"


class Vault:
    def __init__(self, folder: Path, key: bytes):
        self.dir = folder
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.aead = AESGCM(key)

    def _path(self, cid: str) -> Path:
        if not ID_RE.match(cid):
            raise ValueError("bad chat id")
        return self.dir / f"{cid}.chat"

    def _seal(self, cid: str, obj: dict) -> bytes:
        nonce = secrets.token_bytes(12)
        return nonce + self.aead.encrypt(nonce, json.dumps(obj).encode(), cid.encode())

    def _open(self, cid: str, blob: bytes) -> dict:
        return json.loads(self.aead.decrypt(blob[:12], blob[12:], cid.encode()))

    def save(self, messages: list[dict], cid: str | None = None, title: str | None = None) -> dict:
        cid = cid or secrets.token_hex(8)
        path = self._path(cid)
        old = self.get(cid) if path.exists() else {}
        first = next((m["content"] for m in messages if m.get("role") == "user"), "")
        chat = {"id": cid, "title": (title or old.get("title") or _title(first))[:80],
                "created": old.get("created", time.time()), "updated": time.time(),
                "messages": [{k: m[k] for k in ("role", "content", "model") if k in m} for m in messages]}
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(self._seal(cid, chat))
        os.replace(tmp, path)
        return {k: chat[k] for k in ("id", "title", "updated")}

    def get(self, cid: str) -> dict:
        return self._open(cid, self._path(cid).read_bytes())

    def rename(self, cid: str, title: str) -> None:
        chat = self.get(cid)
        self.save(chat["messages"], cid, title.strip() or chat["title"])

    def delete(self, cid: str) -> None:
        self._path(cid).unlink(missing_ok=True)

    def list(self) -> list[dict]:
        out = []
        for p in self.dir.glob("*.chat"):
            try:
                c = self.get(p.stem)
            except Exception:  # unreadable or tampered: skip it rather than break the list
                continue
            out.append({"id": c["id"], "title": c["title"], "updated": c["updated"], "count": len(c["messages"])})
        return sorted(out, key=lambda c: -c["updated"])


def _title(text: str) -> str:
    words = text.strip().split()
    t = " ".join(words[:8])
    return (t + "…") if len(words) > 8 else (t or "New chat")
