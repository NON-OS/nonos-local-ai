"""Setup, part three: check downloaded files and add them to server/models.json."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
from pathlib import Path

from setup_detect import MODELS_JSON, VERIFIED, by_id


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(m: dict, models_home: Path, log=print) -> bool:
    """Sizes always; sha256 when the catalog has one. Results are cached per file size and mtime."""
    d = Path(models_home) / m["dir"]
    cache_file = d / VERIFIED
    try:
        cache = json.loads(cache_file.read_text())
    except (OSError, ValueError):
        cache = {}
    good = True
    for f in m["files"]:
        p = d / f["name"]
        if not p.is_file():
            log(f"  missing  {p}")
            good = False
            continue
        st = p.stat()
        if st.st_size != f["bytes"]:
            log(f"  wrong size  {f['name']}: {st.st_size} bytes, expected {f['bytes']}")
            good = False
            continue
        if not f.get("sha256"):
            log(f"  size ok  {f['name']} (no published sha256)")
            continue
        c = cache.get(f["name"], {})
        if c.get("sha256") == f["sha256"] and c.get("bytes") == st.st_size and c.get("mtime") == st.st_mtime:
            log(f"  ok       {f['name']} (checked before)")
            continue
        log(f"  hashing  {f['name']} ...")
        got = _sha256(p)
        if got != f["sha256"]:
            log(f"  BAD sha256 {f['name']}: {got}")
            good = False
            continue
        cache[f["name"]] = {"sha256": got, "bytes": st.st_size, "mtime": st.st_mtime}
        log(f"  ok       {f['name']}")
    with contextlib.suppress(OSError):
        cache_file.write_text(json.dumps(cache, indent=1))
    return good


def registry_entry(m: dict) -> dict:
    e = {"label": m["label"], "note": m["note"], "kind": "llama", "path": m["dir"],
         "ram_gb": m["ram_gb"], "tok_s": m["tok_s"], "uncensored": m["uncensored"], "roles": m["roles"]}
    for k in ("args", "engine", "file", "moe_cache"):   # big models: the NØNOS engine and its expert cache
        if m.get(k):
            e[k] = m[k]
    return e


def merge_models(existing: dict, entries: dict, default: str | None = None) -> dict:
    """Keep every existing entry as it is, add new ones, put `default` first."""
    merged = dict(existing)
    for k, v in entries.items():
        merged.setdefault(k, v)
    if default and default in merged:
        merged = {default: merged[default], **{k: v for k, v in merged.items() if k != default}}
    return merged


def register(ids: list[str], catalog: dict, *, default: str | None = None,
             path: Path = MODELS_JSON, dry_run: bool = False, log=print) -> dict:
    cat = by_id(catalog)
    existing = json.loads(path.read_text()) if path.exists() else {}
    merged = merge_models(existing, {i: registry_entry(cat[i]) for i in ids}, default)
    added = [k for k in merged if k not in existing]
    if list(merged) == list(existing) and not added:
        log(f"{path.name}: nothing to change ({', '.join(merged)})")
        return merged
    log(f"{path.name}: " + (f"add {', '.join(added)}; " if added else "") + f"default {next(iter(merged))}; order {', '.join(merged)}")
    if dry_run:
        log("dry run: models.json not written")
        return merged
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(merged, indent=2) + "\n")
    os.replace(tmp, path)
    return merged
