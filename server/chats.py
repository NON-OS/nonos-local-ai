"""Chat history, encrypted on disk (see vault.py)."""

from __future__ import annotations

import threading

from config import HOME, log, vault


_VAULT = None
_VAULT_LOCK = threading.Lock()


def chat_vault():
    """The encrypted chat store, opened on first use (the key comes from the Keychain)."""
    global _VAULT
    if vault is None:
        raise RuntimeError("chat history needs the cryptography package")
    with _VAULT_LOCK:
        if _VAULT is None:
            key, where = vault.load_key(HOME)
            _VAULT = vault.Vault(HOME / "chats", key)
            log(f"chat history: encrypted, key in the {where}")
        return _VAULT
