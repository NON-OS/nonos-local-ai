"""Signed receipts for answers, and the model fingerprints they name."""

from __future__ import annotations

from pathlib import Path

from config import HOME, MODELS, log, receipt

SIGNER = receipt.Signer(HOME) if receipt else None
FINGERPRINTS = receipt.Fingerprints(HOME) if receipt else None


def model_dir(key: str) -> Path:
    p = HOME / MODELS[key]["path"]
    return p if p.is_dir() else p.parent


def model_record(key: str) -> dict:
    fp = FINGERPRINTS.get(model_dir(key))
    return {"name": key, "label": MODELS[key]["label"], "runtime": MODELS[key]["kind"],
            "dir": str(model_dir(key).relative_to(HOME / "models")) if (HOME / "models") in model_dir(key).parents else model_dir(key).name,
            **fp}


def sign_receipt(body: dict) -> dict | None:
    if not SIGNER:
        return None
    try:
        return SIGNER.sign(body)
    except Exception as e:
        log(f"receipt failed: {e}")
        return None
