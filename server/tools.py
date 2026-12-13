"""The agent's tools. Every path goes through inside_sandbox, every command
through the safety filter and sandbox-exec, every fetch through check_fetch_url."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from config import FORBIDDEN_CMD, SANDBOX
from safety import FetchRefused, check_fetch_url
from sandbox import _LOCAL, inside_sandbox, path_allowed, root, seatbelt_profile
from tor import TOR, tor_proxy_for


def strip_html(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|svg).*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    return re.sub(r"\s+", " ", text).strip()


SKIP_DIRS = {".git", "Library", "target", "node_modules", "__pycache__", ".venv", "venv", "build", "dist", ".cache"}


def tree(base: Path, depth: int = 3, limit: int = 400) -> str:
    out = []
    def walk(d: Path, level: int) -> None:
        if len(out) >= limit:
            return
        try:
            items = sorted(d.iterdir(), key=lambda x: (x.is_file(), x.name))
        except OSError:
            return
        for i in items:
            if i.name in SKIP_DIRS or (i.name.startswith(".") and i.name not in (".github",)):
                continue
            rel = i.relative_to(base)
            if i.is_symlink():                # never follow links: one may point at ~/.ssh
                ok = path_allowed(str(base), str(rel))
                out.append(f"{rel}@  (link{'' if ok else ' to outside the work folder'})")
            elif i.is_dir():
                out.append(f"{rel}/")
                if level < depth:
                    walk(i, level + 1)
            else:
                out.append(f"{rel}  {i.stat().st_size}b")
            if len(out) >= limit:
                out.append("[more files not shown]")
                return
    walk(base, 1)
    return "\n".join(out) or "(empty)"


def _job_local(name: str, default):
    return getattr(_LOCAL, name, default)


def run_env(net: str, isolation: str) -> dict:
    """Environment for agent commands. HOME is the sandbox; with net=tor every
    proxy variable points at Tor with this job's isolation username."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(SANDBOX),
           "CARGO_HOME": str(SANDBOX / ".cargo"), "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", str(Path.home() / ".rustup")),
           "LANG": "en_US.UTF-8", "TERM": "dumb"}
    if net == "tor":
        proxy = tor_proxy_for(isolation)
        for k in ("ALL_PROXY", "HTTPS_PROXY", "HTTP_PROXY", "all_proxy", "https_proxy", "http_proxy"):
            env[k] = proxy
    else:
        # offline: fail fast instead of retrying a network the sandbox will never give
        env.update({"CARGO_NET_OFFLINE": "true", "PIP_NO_INDEX": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"})
    return env


def run_tool(name: str, args: dict) -> str:
    base = root()
    if name == "list_dir":
        path = inside_sandbox(args.get("path", "."))
        items = sorted(path.iterdir())[:300]
        return "\n".join(("l " if i.is_symlink() else "d " if i.is_dir() else "f ") + str(i.relative_to(os.path.realpath(base)))
                         for i in items) or "(empty)"
    if name == "tree":
        return tree(inside_sandbox(args.get("path", ".")), int(args.get("depth", 3)))
    if name == "read_file":
        path = inside_sandbox(args["path"])
        lines = path.read_text(errors="replace").splitlines()
        a = max(1, int(args.get("start", 1)))
        b = min(len(lines), int(args.get("end", a + 799)))
        body = "\n".join(f"{n:5d}  {lines[n - 1]}" for n in range(a, b + 1))
        more = f"\n[lines {b + 1}-{len(lines)} not shown; read again with start/end]" if b < len(lines) else ""
        return f"{path.relative_to(os.path.realpath(base))}  ({len(lines)} lines)\n{body}{more}"
    if name == "write_file":
        path = inside_sandbox(args["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(args.get("content", ""))
        return f"wrote {len(args.get('content', ''))} bytes to {path.relative_to(os.path.realpath(base))}"
    if name == "edit_file":
        path = inside_sandbox(args["path"])
        text = path.read_text(errors="replace")
        old, new = args["old"], args.get("new", "")
        count = text.count(old)
        if count == 0:
            if "[REDACTED" in old:
                raise ValueError("old text includes a secret that was hidden from you; edit lines around it instead")
            raise ValueError("old text not found; read_file the exact lines and copy them exactly, including indentation")
        if count > 1 and not args.get("all"):
            raise ValueError(f"old text appears {count} times; include more surrounding lines to make it unique, or pass \"all\": true")
        path.write_text(text.replace(old, new) if args.get("all") else text.replace(old, new, 1))
        line = text[: text.find(old)].count("\n") + 1
        return f"edited {path.relative_to(os.path.realpath(base))} at line {line}: -{old.count(chr(10)) + 1} +{new.count(chr(10)) + 1} lines" + (f" ({count} places)" if count > 1 else "")
    if name == "search":
        pattern = args["pattern"]
        where = inside_sandbox(args.get("path", "."))
        excl = [f"--exclude-dir={d}" for d in SKIP_DIRS]
        # -r without -R/-S: BSD grep does not follow symlinks below the start path
        p = subprocess.run(["grep", "-rnI", "-E", "--max-count=8", *excl, "-e", pattern, str(where)],
                           cwd=os.path.realpath(base), capture_output=True, text=True, timeout=30)
        out = p.stdout.replace(os.path.realpath(base) + os.sep, "")
        return out[:20000] or "(no matches)"
    if name == "run":
        cmd = args["command"]
        if FORBIDDEN_CMD.search(cmd):
            raise PermissionError("command refused by the safety filter")
        net = _job_local("net", "off")
        env = run_env(net, "nonos-" + _job_local("jid", "run"))
        p = subprocess.run(["/usr/bin/sandbox-exec", "-p", seatbelt_profile(net), "/bin/zsh", "-c", cmd], cwd=base, env=env, capture_output=True,
                           text=True, timeout=int(args.get("timeout", 300)))
        out = (p.stdout + ("\n" + p.stderr if p.stderr else ""))[-20000:]
        return f"exit {p.returncode}\n{out}"
    if name == "web_fetch":
        if _job_local("net", "off") != "tor":
            raise FetchRefused("fetch refused: the internet is off for this task. Work from the files in the folder, "
                               "or ask the user to pick tor under INTERNET.")
        url = str(args["url"]).strip()
        why = check_fetch_url(url, _job_local("seen", ""))
        if why:
            raise FetchRefused(f"fetch refused: {why}")
        raw = TOR.fetch(url, isolation="nonos-" + _job_local("jid", "fetch"), via_tor=True)
        return strip_html(raw.decode("utf-8", "replace"))[:15000]
    raise ValueError(f"unknown tool {name}")
