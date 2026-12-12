"""Chat history, encrypted on disk (see vault.py)."""

from __future__ import annotations

import threading

from config import HOME, log, vault


class _ChatStore:
    """The encrypted chat store, opened on first use (the key comes from the Keychain)."""

    def __init__(self) -> None:
        self.vault = None
        self.key_where = ""
        self.lock = threading.Lock()

    def open(self):
        if vault is None:
            raise RuntimeError("chat history needs the cryptography package")
        with self.lock:
            if self.vault is None:
                key, self.key_where = vault.load_key(HOME)
                self.vault = vault.Vault(HOME / "chats", key)
                log(f"chat history: encrypted, key in the {self.key_where}")
            return self.vault


STORE = _ChatStore()
chat_vault = STORE.open
