"""First-run setup for NØNOS LOCAL: look at the Mac, pick the models that fit.

    python server/setup_plan.py detect     what this machine is
    python server/setup_plan.py plan       which models fit, and why
    python server/setup_plan.py json       detect + plan as JSON (same as plan_json())

Helpers used by scripts/setup.sh and scripts/get-models.sh:

    files <id>...             repo, folder, file, bytes, sha256 per line (tab separated)
    ids [--only a,b]          the ids the plan picks, one per line
    verify <id>...            check sizes and sha256 of downloaded files
    register [--dry-run] [--default <id>] <id>...
                              add entries to server/models.json (backup in models.json.bak)

Standard library only. detect() also runs on Linux, so the tests run anywhere;
plan() is a pure function of what detect() returns and the catalog.
"""


from __future__ import annotations

import json
import sys
from pathlib import Path

# Run as a script with python -I, which leaves this folder off sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_detect import (BANDWIDTH, CATALOG, DISK_HEADROOM_GB, GB, GIB, HEADROOM_GB,  # noqa: E402,F401
                          HEADROOM_SMALL_GB, MAX_MODELS, MODELS_JSON, ROOT, VERIFIED, by_id, detect,
                          home, installed, load_catalog)
from setup_fit import chip_family, disk_gb, format_detect, format_plan, plan, plan_json, speed  # noqa: E402,F401
from setup_models import merge_models, register, registry_entry, verify  # noqa: E402,F401


# ---------------------------------------------------------------- CLI

def _ids_arg(args: list[str], cat: dict) -> list[str]:
    ids = [i for a in args for i in a.split(",") if i]
    bad = [i for i in ids if i not in cat]
    if bad:
        sys.exit(f"unknown model {' '.join(bad)} (known: {' '.join(cat)})")
    return ids


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "plan"
    rest = argv[1:]
    catalog = load_catalog()
    cat = by_id(catalog)
    if cmd == "detect":
        print(format_detect(detect(catalog=catalog)))
    elif cmd == "plan":
        hw = detect(catalog=catalog)
        print(format_detect(hw))
        print()
        print(format_plan(plan(hw, catalog)))
    elif cmd == "json":
        print(json.dumps(plan_json(), indent=2))
    elif cmd == "ids":
        only = _ids_arg(rest[rest.index("--only") + 1:rest.index("--only") + 2], cat) if "--only" in rest else []
        if only:
            print("\n".join(only))
        else:
            p = plan(detect(catalog=catalog), catalog)
            print("\n".join(c["id"] for c in p["chosen"]))
    elif cmd == "files":
        for i in _ids_arg(rest, cat):
            m = cat[i]
            for f in m["files"]:
                print("\t".join([m["id"], m["repo"], m["dir"], f["name"], str(f["bytes"]), f.get("sha256") or "-"]))
    elif cmd == "verify":
        ok = True
        for i in _ids_arg(rest, cat):
            print(f"{i}:")
            ok = verify(cat[i], home()) and ok
        return 0 if ok else 1
    elif cmd == "register":
        dry = "--dry-run" in rest
        default = None
        if "--default" in rest:
            default = rest[rest.index("--default") + 1]
            rest = [a for j, a in enumerate(rest) if j not in (rest.index("--default"), rest.index("--default") + 1)]
        ids = _ids_arg([a for a in rest if a != "--dry-run"], cat)
        register(ids, catalog, default=default, dry_run=dry)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
