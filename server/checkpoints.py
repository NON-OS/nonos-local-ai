"""Undo for the agent: a private git history of each work folder, kept outside it."""
from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

from config import HOME
from tools import SKIP_DIRS


class Checkpoints:
    """A private git history of the work folder, kept outside it (the user's own .git is never touched).
    One snapshot before every change, so any step can be undone."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.git_dir = HOME / "checkpoints" / (hashlib.sha256(str(folder).encode()).hexdigest()[:16] + ".git")
        if not self.git_dir.exists():
            self.git_dir.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(self.git_dir.parent, 0o700)   # copies of the user's files: this user only
            self.git("init", "-q")
            (self.git_dir / "info").mkdir(exist_ok=True)
            (self.git_dir / "info" / "exclude").write_text("\n".join(["/.git/", *[f"{d}/" for d in SKIP_DIRS]]) + "\n")

    def git(self, *a: str) -> str:
        p = subprocess.run(["git", f"--git-dir={self.git_dir}", f"--work-tree={self.folder}", "-c", "user.name=nonos-local",
                            "-c", "user.email=agent@localhost", "-c", "commit.gpgsign=false", *a],
                           capture_output=True, text=True, timeout=120)
        if p.returncode != 0 and a[0] not in ("diff",):
            raise RuntimeError(p.stderr.strip()[:300])
        return p.stdout

    def snap(self, label: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", label)
        return self.git("rev-parse", "HEAD").strip()

    def restore(self, commit: str) -> None:
        self.snap("before undo")
        self.git("reset", "-q", "--hard", commit)

    def diff(self, a: str, b: str = "HEAD") -> str:
        return self.git("diff", "--stat", a, b)
