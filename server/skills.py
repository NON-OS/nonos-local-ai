"""Skills: methods the agent loads when a task needs them.

A skill is a folder with a SKILL.md: a front matter with its name and one line saying when to use it, then the
method itself. The agent's system prompt lists only the names and those lines; the agent loads the full method
with the skill tool when the task calls for it, so a long method costs context only in the jobs that use it.

Built-in skills ship in server/skills/. The user's own go in ~/local-ai/skills/<name>/SKILL.md and replace a
built-in skill of the same name. Skills are the user's and NØNOS LOCAL's own instructions, so their text is
given to the model as instructions, not fenced as untrusted data like a web page or a file in the project."""
from __future__ import annotations

import re
from pathlib import Path

BUILTIN = Path(__file__).resolve().parent / "skills"
USER = Path.home() / "local-ai" / "skills"
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
MAX_BYTES = 64_000


def _parse(path: Path) -> dict | None:
    try:
        text = path.read_text(encoding="utf-8")[:MAX_BYTES]
    except (OSError, UnicodeDecodeError):
        return None
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.S)
    if not m:
        return None
    meta = {}
    for line in m.group(1).splitlines():
        k, sep, v = line.partition(":")
        if sep:
            meta[k.strip()] = v.strip().strip('"').strip("'")
    name, when = meta.get("name", ""), meta.get("description", "")
    if not NAME.match(name) or not when or name != path.parent.name:
        return None
    return {"name": name, "when": when, "body": m.group(2).strip(), "source": "user" if USER in path.parents else "built-in"}


def load() -> dict[str, dict]:
    """Every valid skill by name; the user's replace built-in ones of the same name."""
    out: dict[str, dict] = {}
    for root in (BUILTIN, USER):
        if root.is_dir():
            for f in sorted(root.glob("*/SKILL.md")):
                if (s := _parse(f)) is not None:
                    out[s["name"]] = s
    return out


def catalog(skills: dict[str, dict] | None = None) -> str:
    """The lines for the system prompt: one per skill, name and when to use it."""
    skills = load() if skills is None else skills
    return "\n".join(f"- {s['name']}: {s['when']}" for s in skills.values()) or "(none installed)"


def get(name: str, skills: dict[str, dict] | None = None) -> str:
    """The method of one skill, ready to hand the model, or an error that lists the real names."""
    skills = load() if skills is None else skills
    s = skills.get(str(name).strip().lower())
    if s is None:
        return f"ERROR: no skill named {name!r}. Installed: {', '.join(skills) or 'none'}."
    return f"SKILL {s['name']} ({s['source']}). Follow this method for the task:\n\n{s['body']}"
