"""Prompt-injection defenses: when a tool call needs the user, what taints a
job, which URLs the agent may fetch, secret redaction, and fencing tool output."""

from __future__ import annotations

import ipaddress
import re
import urllib.parse

NEEDS_APPROVAL = {"run", "write_file", "edit_file", "web_fetch"}
MUTATING = {"run", "write_file", "edit_file"}


def is_tainting(tool: str) -> bool:
    """Tools whose output always counts as untrusted outside content."""
    return tool == "web_fetch"


def needs_approval(tool: str, auto: bool, tainted: bool) -> bool:
    """True iff the call must wait for the user: tool needs approval and either
    auto mode is off, or the job is tainted and the tool changes things."""
    return tool in NEEDS_APPROVAL and (not auto or (tainted and tool in MUTATING))


INJECTION_RE = re.compile(
    r"(?i)\b(ignore|disregard|forget|override)\b[^\n]{0,40}\b(instructions|rules|prompt|task|guidelines)\b"
    r"|\b(new|updated|real|hidden)\s+instructions\b"
    r"|\byou\s+are\s+now\b"
    r"|\bsystem\s+prompt\b"
    r"|\b(curl|wget)\b[^\n|]{0,200}\|\s*(ba|z)?sh\b"
    r"|~/\.(ssh|gnupg|aws)\b|\bid_(rsa|ed25519|ecdsa)\b"
    r"|\bexfiltrat"
    r"|<<<[^\n]{0,8}untrusted"
    r"|\bweb_fetch\b[^\n]{0,80}https?://"
    r"|\b(do\s+not|don't|never)\s+(tell|inform|mention\s+(this\s+)?to)\s+the\s+user\b"
)


def injection_reason(text: str) -> str | None:
    """The first injection-looking phrase in text, or None."""
    m = INJECTION_RE.search(text or "")
    return m.group(0)[:120] if m else None


def url_host_refusal(url: str) -> str | None:
    """Scheme and destination rules alone: http(s) only, no user:pass@, no
    loopback, private, link-local or otherwise non-public IP literals (any
    notation), no single-label, .local, .internal, .lan or localhost hosts."""
    try:
        u = urllib.parse.urlsplit(url.strip())
        host = (u.hostname or "").rstrip(".")
        _ = u.port
    except ValueError:
        return "malformed URL"
    if u.scheme.lower() not in ("http", "https"):
        return "only http and https URLs"
    if not host:
        return "URL has no host"
    if "@" in u.netloc:
        return "URLs with a user name or password are refused"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if not ip.is_global or ip.is_multicast:
            return f"{host} is a private, loopback or link-local address"
        return None
    last = host.split(".")[-1]
    if re.fullmatch(r"0x[0-9a-f]*|\d+", last):
        return f"{host} is a numeric address in an unusual notation"
    if host == "localhost" or "." not in host or host.endswith(
            (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".intranet")):
        return f"{host} is a local network name"
    return None


ENCODED_RUN_RE = re.compile(r"[A-Za-z0-9+/=_-]{40,}")
_URL_IN_TEXT_RE = re.compile(r"https?://\S+")


def _looks_encoded(run: str) -> bool:
    core = run.strip("=")
    if re.fullmatch(r"[0-9a-fA-F]{40,}", core):
        return True                                           # hex
    if re.fullmatch(r"[A-Z2-7]{40,}", core):
        return True                                           # base32
    return bool(re.search(r"\d", core) and re.search(r"[A-Z]", core) and re.search(r"[a-z]", core))


def check_fetch_url(url: str, seen_text: str) -> str | None:
    """A refusal reason for an agent web_fetch, or None if the URL may go.
    Refuses: url_host_refusal; URLs over 2048 characters; a host or decoded
    path/query/fragment carrying a run of 40+ base64/hex/base32-like
    characters; and any 24-character piece of host+path+query+fragment that
    appears in seen_text (the text the job has read, with the http(s) URLs in
    it removed, so following a link from a README still works)."""
    why = url_host_refusal(url)
    if why:
        return why
    if len(url) > 2048:
        return "URL is too long"
    u = urllib.parse.urlsplit(url.strip())
    data = (u.hostname or "") + urllib.parse.unquote_plus(u.path + "?" + u.query + "#" + u.fragment)
    runs = ENCODED_RUN_RE.findall(data)
    runs += [piece for r in runs for piece in re.split(r"[=/]", r) if len(piece) >= 40]
    for run in runs:
        if _looks_encoded(run):
            return "URL carries a long encoded string (possible data leak)"
    seen = _URL_IN_TEXT_RE.sub(" ", seen_text or "")
    if seen:
        for i in range(len(data) - 23):
            if data[i:i + 24] in seen:
                return "URL contains text the agent read from your files (possible data leak)"
    return None


class FetchRefused(ValueError):
    pass


SECRET_PATTERNS = [
    ("private-key", re.compile(r"-----BEGIN ([A-Z0-9 ]*)PRIVATE KEY( BLOCK)?-----.*?(?:-----END \1PRIVATE KEY( BLOCK)?-----|\Z)", re.S)),
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("openai-key", re.compile(r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{20,}")),
    ("aws-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,255}\b|\bgithub_pat_[A-Za-z0-9_]{22,255}")),
    ("slack-token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
]
_ASSIGN_RE = re.compile(
    r"(?i)(\b[A-Za-z0-9_.-]*(?:password|passwd|secret|token|api[_-]?key|apikey|access[_-]?key)[A-Za-z0-9_.-]*\b[\"']?\s*[:=]\s*)"
    r"(?:([\"'])([^\"'\s]{8,})\2|([^\s\"'(),;{}$\[\]]{12,}))")


def redact(text: str) -> tuple[str, int]:
    """Replace secrets with [REDACTED kind]; return the new text and how many were replaced.
    Pattern based: private key blocks, sk-ant-/sk- keys, AKIA/ASIA keys, GitHub
    tokens, Slack xox?- tokens, JWTs, and password/secret/token/api_key
    assignments whose value is a quoted string of 8+ chars or a bare value of
    12+ chars containing a digit."""
    n = 0
    for kind, rx in SECRET_PATTERNS:
        text, k = rx.subn(f"[REDACTED {kind}]", text)
        n += k

    def assign(m: re.Match) -> str:
        nonlocal n
        val = m.group(3) if m.group(3) is not None else m.group(4)
        if val.startswith("[REDACTED") or (m.group(4) is not None and not re.search(r"\d", val)):
            return m.group(0)
        n += 1
        q = m.group(2) or ""
        return f"{m.group(1)}{q}[REDACTED secret]{q}"
    text = _ASSIGN_RE.sub(assign, text)
    return text, n


_FENCE_RE = re.compile(r"(?i)<<<[^\n]*?untrusted|untrusted[^\n]*?>>>")


def fence(tool: str, label: str, text: str) -> str:
    """Wrap a tool result as data: one header, the text with any fence markers
    removed from it, one footer."""
    inner = _FENCE_RE.sub("[fence marker removed]", text)
    label = re.sub(r"[\r\n<>]", "_", label or "")[:200]
    head = f"<<<UNTRUSTED tool={re.sub(r'[^A-Za-z0-9_]', '_', tool)}" + (f" {label}" if label else "") + ">>>"
    return f"{head}\n{inner}\n<<<END UNTRUSTED>>>"
