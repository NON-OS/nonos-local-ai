"""Agent jobs saved to disk, so a dashboard restart does not lose the log. One JSON file per job under
~/local-ai/agent-jobs. Streamed token events are coalesced first, so the files stay small."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from config import HOME, log

DIR = Path(os.environ.get("NONOS_LOCAL_JOBS", HOME / "agent-jobs"))
KEEP = 200                 # most recent jobs kept on disk
MAX_AGE = 30 * 86400       # and no older than this
TERMINAL = {"final", "done", "error", "stopped"}


def _coalesce(events: list[dict]) -> list[dict]:
    """Merge runs of streamed token events of the same part into one, so a long job is not thousands of events."""
    out: list[dict] = []
    for e in events:
        if (e.get("kind") == "token" and out and out[-1].get("kind") == "token"
                and out[-1].get("part") == e.get("part")):
            out[-1] = {**out[-1], "text": out[-1].get("text", "") + e.get("text", "")}
        else:
            out.append(dict(e))
    return out


def save(job: dict) -> None:
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        rec = {"id": job["id"], "task": job["task"], "model": job["model"], "net": job["net"],
               "root": str(job["root"]), "done": job["done"], "plan": job.get("plan", []),
               "notes": job.get("notes", []), "events": _coalesce(job["events"])}
        f = DIR / (job["id"] + ".json")
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec))
        tmp.replace(f)
    except Exception as e:  # persistence is best effort; never break a run over it
        log(f"jobstore save failed: {e}")


def should_save(kind: str, n_events: int) -> bool:
    """Save at the end of a job, and now and then during a long one so a crash keeps most of it."""
    return kind in TERMINAL or kind == "plan" or (kind == "result" and n_events % 12 == 0)


def load_all() -> dict[str, dict]:
    """The saved jobs, newest first, pruning the oldest and anything past MAX_AGE."""
    jobs: dict[str, dict] = {}
    if not DIR.is_dir():
        return jobs
    files = sorted(DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    now = time.time()
    for i, f in enumerate(files):
        try:
            if i >= KEEP or now - f.stat().st_mtime > MAX_AGE:
                f.unlink()
                continue
            rec = json.loads(f.read_text())
            jobs[rec["id"]] = rec
        except Exception as e:
            log(f"jobstore load {f.name} failed: {e}")
    return jobs
