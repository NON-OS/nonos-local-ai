"""Settings read once at start: where things live, ports, Tor, and the paths
and commands the agent may never touch. Every other module imports from here."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

try:
    import receipt
except ImportError:          # cryptography missing: everything works, answers are just not signed
    receipt = None
try:
    import vault
except ImportError:          # cryptography missing: chats then live only in the browser
    vault = None


ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("NONOS_LOCAL_HOME", Path.home() / "local-ai"))
WEB = ROOT / "web"
MODELS = json.loads((ROOT / "server" / "models.json").read_text())
DEFAULT_MODEL = next(iter(MODELS))   # the first entry in models.json
HOST = "127.0.0.1"
PORT = int(os.environ.get("NONOS_LOCAL_PORT", "7777"))
BACKEND_PORT = int(os.environ.get("NONOS_LOCAL_BACKEND_PORT", "8801"))
SANDBOX = Path(os.environ.get("NONOS_LOCAL_SANDBOX", HOME / "workspace")).resolve()
# "Tor only": nothing NØNOS LOCAL sends may leave this Mac except through Tor, and the Tor
# switch stays on. Kept as a file so the download and build scripts honour it too.
TOR_ONLY_FILE = HOME / "tor-only"


def tor_only() -> bool:
    return os.environ.get("NONOS_LOCAL_TOR_ONLY") == "1" or TOR_ONLY_FILE.exists()


TOR_PROXY = os.environ.get("NONOS_LOCAL_TOR", "socks5h://127.0.0.1:9050")
TOR_CONTROL_PORT = int(os.environ.get("NONOS_LOCAL_TOR_CONTROL", "9051"))

# Paths and commands the agent may never touch, whatever the model asks for.
# Add your own with NONOS_LOCAL_PROTECT="/path/one:/path/two".
FORBIDDEN_PATHS = [Path.home() / p for p in (
    ".ssh", ".gnupg", ".aws", ".config/gh", ".netrc", "Library/Keychains",
    "Library/Application Support/Google/Chrome", "Library/Application Support/Firefox",
    "Library/Messages", "Library/Mail", "Library/Safari", "Library/Cookies",
    "Library/Application Support/BraveSoftware", "Library/Application Support/Arc",
    ".zsh_history", ".bash_history", ".python_history", ".lesshst", ".viminfo",
)] + [HOME / p for p in (
    "receipts", "checkpoints", "chats", "chats.key", "dashboard.log", "backend.log", "models",
)] + [Path(os.path.expanduser(p)) for p in os.environ.get("NONOS_LOCAL_PROTECT", "").split(":") if p]
FORBIDDEN_CMD = re.compile(
    r"\b(sudo|su|doas|bputil|csrutil|nvram|kmutil|diskutil|launchctl|security|"
    r"osascript|shutdown|reboot|mkfs|dd)\b|rm\s+-[a-z]*r[a-z]*f?\s+(/|~|\$HOME)(\s|$)|"
    r"curl[^|]*\|\s*(ba|z)?sh|wget[^|]*\|\s*(ba|z)?sh|\.keys|\.seed|\.pem|id_rsa|id_ed25519"
)


def log(msg: str) -> None:
    print(time.strftime("[%H:%M:%S] ") + msg, flush=True)
