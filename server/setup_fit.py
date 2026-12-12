"""Setup, part two: which models fit this machine, and the plain-text report.
plan() is a pure function of what detect() returns and the catalog."""

from __future__ import annotations

import re
from pathlib import Path

from setup_detect import (BANDWIDTH, CATALOG, DISK_HEADROOM_GB, GB, GIB, HEADROOM_GB, HEADROOM_SMALL_GB,
                          MAX_MODELS, detect, load_catalog)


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
