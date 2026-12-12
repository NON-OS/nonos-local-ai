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

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "server" / "catalog.json"
MODELS_JSON = ROOT / "server" / "models.json"

GB = 1e9                     # model and disk sizes are decimal GB, as Hugging Face shows them
GIB = 1 << 30                # a "24 GB" Mac has 24 GiB
HEADROOM_GB = 6.0            # left for macOS and apps while one model is loaded
HEADROOM_SMALL_GB = 3.0      # on 8 GB Macs
DISK_HEADROOM_GB = 10.0
MAX_MODELS = 2               # a main model and a fast one; only one is loaded at a time
VERIFIED = ".nonos-verified.json"

# Memory bandwidth in GB/s from Apple's spec pages, lowest configuration of each chip.
# Speed scales with it; unknown chips get no speed scaling.
BANDWIDTH = {
    "M1": 68, "M1 Pro": 200, "M1 Max": 400, "M1 Ultra": 800,
    "M2": 100, "M2 Pro": 200, "M2 Max": 400, "M2 Ultra": 800,
    "M3": 100, "M3 Pro": 150, "M3 Max": 300, "M3 Ultra": 819,
    "M4": 120, "M4 Pro": 273, "M4 Max": 410,
    "M5": 153,
}


def home() -> Path:
    return Path(os.environ.get("NONOS_LOCAL_HOME", str(Path.home() / "local-ai")))


def load_catalog(path: Path = CATALOG) -> dict:
    return json.loads(Path(path).read_text())


def by_id(catalog: dict) -> dict:
    return {m["id"]: m for m in catalog["models"]}


# ---------------------------------------------------------------- detect

def _run(cmd: list[str], timeout: float = 5) -> str | None:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def _sysctl(name: str) -> str | None:
    return _run(["sysctl", "-n", name])


def _int(s: str | None) -> int | None:
    try:
        return int(s) if s is not None else None
    except ValueError:
        return None


def _existing(p: Path) -> Path:
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


def detect(models_home: Path | None = None, catalog: dict | None = None) -> dict:
    """What this machine is. Missing facts are None, never an exception."""
    h = Path(models_home) if models_home else home()
    system = platform.system()
    hw = {
        "os": system, "arch": platform.machine(), "chip": None, "apple_silicon": False,
        "p_cores": None, "e_cores": None, "gpu_cores": None, "mem_bytes": None,
        "macos": None, "home": str(h), "disk_free_bytes": None,
        "llama_server": None, "tor": None, "venv": False, "hf": False, "installed": [],
    }
    if system == "Darwin":
        hw["chip"] = _sysctl("machdep.cpu.brand_string")
        # hw.optional.arm64 is 1 on Apple Silicon even for a Python running under Rosetta
        hw["apple_silicon"] = _sysctl("hw.optional.arm64") == "1"
        hw["p_cores"] = _int(_sysctl("hw.perflevel0.physicalcpu"))
        hw["e_cores"] = _int(_sysctl("hw.perflevel1.physicalcpu"))
        hw["mem_bytes"] = _int(_sysctl("hw.memsize"))
        hw["macos"] = _run(["sw_vers", "-productVersion"])
        out = _run(["ioreg", "-r", "-c", "AGXAccelerator", "-d", "1"])
        m = re.search(r'"gpu-core-count"\s*=\s*(\d+)', out or "")
        hw["gpu_cores"] = int(m.group(1)) if m else None
    else:
        try:
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.lower().startswith(("model name", "hardware")):
                    hw["chip"] = line.split(":", 1)[1].strip()
                    break
        except OSError:
            pass
        try:
            hw["mem_bytes"] = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        except (ValueError, OSError, AttributeError):
            pass
        hw["p_cores"] = os.cpu_count()
    try:
        hw["disk_free_bytes"] = shutil.disk_usage(_existing(h)).free
    except OSError:
        pass
    hw["llama_server"] = shutil.which("llama-server") or (
        "/opt/homebrew/bin/llama-server" if Path("/opt/homebrew/bin/llama-server").exists() else None)
    hw["tor"] = shutil.which("tor") or ("/opt/homebrew/bin/tor" if Path("/opt/homebrew/bin/tor").exists() else None)
    hw["venv"] = (h / "venv" / "bin" / "python").exists()
    hw["hf"] = (h / "venv" / "bin" / "hf").exists()
    try:
        hw["installed"] = installed(catalog or load_catalog(), h)
    except (OSError, ValueError):
        hw["installed"] = []
    return hw


def installed(catalog: dict, models_home: Path) -> list[str]:
    """Catalog ids whose files are all on disk at the expected size."""
    out = []
    for m in catalog["models"]:
        d = Path(models_home) / m["dir"]
        if all((d / f["name"]).is_file() and (d / f["name"]).stat().st_size == f["bytes"] for f in m["files"]):
            out.append(m["id"])
    return out


# ---------------------------------------------------------------- plan

def _version(s: str | None) -> tuple:
    try:
        return tuple(int(x) for x in (s or "").split("."))
    except ValueError:
        return ()


def chip_family(chip: str | None) -> str | None:
    m = re.search(r"Apple (M\d+)(?: (Pro|Max|Ultra))?", chip or "")
    if not m:
        return None
    return m.group(1) + (" " + m.group(2) if m.group(2) else "")


def disk_gb(m: dict) -> float:
    return sum(f["bytes"] for f in m["files"]) / GB


def speed(m: dict, chip: str | None, catalog: dict) -> tuple[int, bool]:
    """(tok/s on this chip, is it a measurement). Scaled by memory bandwidth."""
    ref = catalog.get("measured_on", {})
    fam = chip_family(chip)
    if fam == chip_family(ref.get("chip")):
        return m["tok_s"], bool(m.get("tok_s_measured"))
    bw = BANDWIDTH.get(fam or "")
    if not bw:
        return m["tok_s"], False
    return round(m["tok_s"] * bw / ref.get("bandwidth_gbs", 153)), False


def _row(m: dict, hw: dict, catalog: dict, have: set, why: str) -> dict:
    tps, measured = speed(m, hw.get("chip"), catalog)
    is_in = m["id"] in have
    return {
        "id": m["id"], "label": m["label"], "family": m["family"], "quant": m.get("quant"),
        "repo": m["repo"], "ram_gb": m["ram_gb"], "disk_gb": round(disk_gb(m), 1),
        "download_gb": 0.0 if is_in else round(disk_gb(m), 1),
        "tok_s": tps, "tok_s_measured": measured, "installed": is_in, "why": why,
    }


def plan(hw: dict, catalog: dict) -> dict:
    """Pick the best set of models that fits. Pure: no I/O."""
    mem = hw.get("mem_bytes") or 0
    mem_gib = mem / GIB
    small = 0 < mem_gib <= 8.5
    headroom = HEADROOM_SMALL_GB if small else HEADROOM_GB
    ram_budget = mem / GB - headroom
    free = (hw.get("disk_free_bytes") or 0) / GB
    disk_budget = free - DISK_HEADROOM_GB
    have = set(hw.get("installed") or [])
    out = {
        "ok": False, "refused": None,
        "machine": {
            "chip": hw.get("chip"), "ram_gb": round(mem_gib) if mem else None,
            "macos": hw.get("macos"), "disk_free_gb": round(free, 1),
        },
        "rules": {
            "ram_for_model_gb": round(ram_budget, 1), "ram_headroom_gb": headroom,
            "disk_for_models_gb": round(disk_budget, 1), "disk_headroom_gb": DISK_HEADROOM_GB,
            "max_models": MAX_MODELS,
        },
        "chosen": [], "also_fits": [], "does_not_fit": [], "download_gb": 0.0, "warnings": [],
    }

    min_macos = catalog.get("min_macos", "14.0")
    if hw.get("os") != "Darwin":
        out["refused"] = f"NØNOS LOCAL runs on macOS with Apple Silicon. This machine runs {hw.get('os') or 'something else'}."
    elif not hw.get("apple_silicon"):
        out["refused"] = "This is an Intel Mac. NØNOS LOCAL needs Apple Silicon (M1 or newer): the models run on its GPU and unified memory."
    elif _version(hw.get("macos")) < _version(min_macos):
        out["refused"] = (f"macOS {hw.get('macos') or 'unknown'} is too old for current llama.cpp builds. "
                          f"Update to macOS {min_macos} or newer.")
    elif not mem:
        out["refused"] = "Could not read how much memory this Mac has."
    if out["refused"]:
        return out

    if not hw.get("llama_server"):
        out["warnings"].append("llama-server is missing: run scripts/install.sh")
    if not hw.get("venv"):
        out["warnings"].append(f"no Python environment in {hw.get('home')}: run scripts/install.sh")
    if not hw.get("tor"):
        out["warnings"].append("Tor is missing: web tools and --tor downloads will not work until scripts/install.sh")

    roles = {f["id"]: f for f in catalog.get("families", [])}
    families = [f["id"] for f in catalog.get("families", [])] or sorted({m["family"] for m in catalog["models"]})
    disk_left = disk_budget
    for fam in families:
        variants = sorted((m for m in catalog["models"] if m["family"] == fam), key=lambda m: -m["quality"])
        what = roles.get(fam, {}).get("what", "")
        picked = None
        for m in variants:
            need_disk = 0.0 if m["id"] in have else disk_gb(m)
            if m["ram_gb"] > ram_budget:
                out["does_not_fit"].append(_row(m, hw, catalog, have,
                    f"needs {m['ram_gb']:.1f} GB RAM; this Mac can give a model {ram_budget:.1f} GB"))
                continue
            if picked is None and len(out["chosen"]) < MAX_MODELS and need_disk <= disk_left:
                left = mem / GB - m["ram_gb"]
                why = f"{what}, leaves {left:.0f} GB free"
                picked = _row(m, hw, catalog, have, why)
                out["chosen"].append(picked)
                disk_left -= need_disk
                continue
            if need_disk > disk_budget:
                out["does_not_fit"].append(_row(m, hw, catalog, have,
                    f"needs {need_disk:.1f} GB disk; {max(disk_budget, 0):.1f} GB free after {DISK_HEADROOM_GB:.0f} GB headroom"))
            elif picked is None and need_disk > disk_left:
                out["does_not_fit"].append(_row(m, hw, catalog, have,
                    f"needs {need_disk:.1f} GB disk; {max(disk_left, 0):.1f} GB left after the picks above"))
            elif picked is not None:
                out["also_fits"].append(_row(m, hw, catalog, have,
                    f"smaller than {picked['quant']}: " + ("faster, a bit less sharp" if m["tok_s"] > picked["tok_s"] else "lower quality")))
            else:
                out["also_fits"].append(_row(m, hw, catalog, have,
                    "fits; the two picks above already cover main and fast use"))
    out["download_gb"] = round(sum(c["download_gb"] for c in out["chosen"]), 1)
    out["ok"] = bool(out["chosen"])
    if not out["chosen"]:
        out["refused"] = ("No model fits. " + (out["does_not_fit"][-1]["why"] if out["does_not_fit"] else "")).strip()
    return out


def plan_json(models_home: Path | None = None, catalog_path: Path = CATALOG) -> dict:
    """detect + plan in one dict. For the dashboard's /api/setup."""
    catalog = load_catalog(catalog_path)
    hw = detect(models_home, catalog)
    return {"hardware": hw, "plan": plan(hw, catalog)}


# ---------------------------------------------------------------- report

def _gb(x: float | None) -> str:
    return "?" if x is None else f"{x:.1f} GB"


def format_detect(hw: dict) -> str:
    cores = ""
    if hw.get("p_cores") is not None:
        cores = f"{hw['p_cores']} performance"
        if hw.get("e_cores") is not None:
            cores += f" + {hw['e_cores']} efficiency"
        cores += " cores"
    ok = lambda b: "yes" if b else "no"  # noqa: E731
    lines = [
        f"chip        {hw.get('chip') or '?'}" + (f", {hw['gpu_cores']} GPU cores" if hw.get("gpu_cores") else ""),
        f"cpu         {cores or '?'}",
        f"memory      {round(hw['mem_bytes'] / GIB) if hw.get('mem_bytes') else '?'} GB",
        f"system      " + (f"macOS {hw['macos']}" if hw.get("macos") else f"{hw.get('os')} {hw.get('arch')}"),
        f"disk free   {_gb((hw.get('disk_free_bytes') or 0) / GB)} on the volume of {hw.get('home')}",
        f"llama.cpp   {hw.get('llama_server') or 'missing'}",
        f"tor         {hw.get('tor') or 'missing'}",
        f"python env  {ok(hw.get('venv'))}, hf CLI {ok(hw.get('hf'))}",
        f"downloaded  {', '.join(hw.get('installed') or []) or 'none'}",
    ]
    return "\n".join(lines)


def _table(rows: list[dict]) -> list[str]:
    hdr = ["id", "model", "RAM", "disk", "speed", "why"]
    data = [[r["id"], r["label"], f"{r['ram_gb']:.1f} GB",
             f"{r['disk_gb']:.1f} GB" + (" have" if r["installed"] else ""),
             (f"{r['tok_s']}" if r["tok_s_measured"] else f"~{r['tok_s']}") + " tok/s", r["why"]] for r in rows]
    w = [max(len(hdr[i]), *(len(d[i]) for d in data)) for i in range(5)]
    right = (2, 4)

    def fmt(c):
        return "  ".join(c[i].rjust(w[i]) if i in right else c[i].ljust(w[i]) for i in range(5)) + "  " + c[5]
    return [fmt(hdr)] + [fmt(d) for d in data]


def format_plan(p: dict) -> str:
    if p.get("refused") and not p.get("chosen"):
        return "cannot set up: " + p["refused"]
    r = p["rules"]
    out = [f"A model can use up to {r['ram_for_model_gb']:.1f} GB RAM ({r['ram_headroom_gb']:.0f} GB kept for macOS), "
           f"{r['disk_for_models_gb']:.1f} GB disk ({r['disk_headroom_gb']:.0f} GB kept free). One model is loaded at a time.",
           "", "Picked for this Mac:"]
    out += ["  " + x for x in _table(p["chosen"])]
    if p["also_fits"]:
        out += ["", "Also fits (not picked):"] + ["  " + x for x in _table(p["also_fits"])]
    if p["does_not_fit"]:
        out += ["", "Does not fit:"] + [f"  {d['id']:<15} {d['why']}" for d in p["does_not_fit"]]
    out += ["", "Speeds with ~ are estimates scaled from our M5 measurements; the rest are measured."]
    for w in p.get("warnings", []):
        out.append("note: " + w)
    out.append(f"To download: {p['download_gb']:.1f} GB")
    return "\n".join(out)


# ---------------------------------------------------------------- verify and register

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
    try:
        cache_file.write_text(json.dumps(cache, indent=1))
    except OSError:
        pass
    return good


def registry_entry(m: dict) -> dict:
    e = {"label": m["label"], "note": m["note"], "kind": "llama", "path": m["dir"],
         "ram_gb": m["ram_gb"], "tok_s": m["tok_s"], "uncensored": m["uncensored"], "roles": m["roles"]}
    if m.get("args"):
        e["args"] = m["args"]
    return e


def merge_models(existing: dict, entries: dict, default: str | None = None) -> dict:
    """Keep every existing entry as it is, add new ones, put `default` first."""
    merged = dict(existing)
    for k, v in entries.items():
        merged.setdefault(k, v)
    if default and default in merged:
        merged = {default: merged[default], **{k: v for k, v in merged.items() if k != default}}
    return merged


def register(ids: list[str], catalog: dict, default: str | None = None,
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
