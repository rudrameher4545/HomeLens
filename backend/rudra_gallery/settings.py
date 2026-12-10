"""Runtime settings stored in the DB, with defaults and validation."""
from __future__ import annotations

from typing import Any

DEFAULTS: dict[str, Any] = {
    "recognition_mode": "strict",      # strict | balanced | manual
    "auto_assign": False,              # only effective once calibration exists
    "det_threshold": 0.5,
    "det_input_size": 640,
    "min_face_px": 24,
    "ai_provider": "auto",             # auto | coreml | cpu
    "max_workers": 2,
    "thumb_quality": 80,
    "cache_limit_mb": 4096,
    "scan_interval_min": 10,
    "indexing_paused": False,
    "calibration": None,
}

# Uncalibrated priors for ArcFace (w600k_r50) cosine similarity. The person score is the mean of the
# top-3 similarities against that person's verified reference faces. These are conservative starting
# points, NOT validated accuracy claims; run calibration on your own confirmed labels.
MODES = {
    "strict":   {"accept": 0.55, "margin": 0.10, "suggest": 0.40, "min_quality": 0.45},
    "balanced": {"accept": 0.45, "margin": 0.07, "suggest": 0.32, "min_quality": 0.30},
    "manual":   {"accept": 9.99, "margin": 9.99, "suggest": 0.32, "min_quality": 0.30},
}
REFERENCE_MIN_QUALITY = 0.40
MAX_REFERENCES = 30
CLUSTER_MIN_QUALITY = 0.35
CLUSTER_THRESHOLD = 0.50

_VALIDATORS = {
    "recognition_mode": lambda v: v in MODES,
    "auto_assign": lambda v: isinstance(v, bool),
    "det_threshold": lambda v: isinstance(v, (int, float)) and 0.3 <= v <= 0.95,
    "det_input_size": lambda v: v in (480, 640, 800, 960, 1280),
    "min_face_px": lambda v: isinstance(v, int) and 12 <= v <= 200,
    "ai_provider": lambda v: v in ("auto", "coreml", "cpu"),
    "max_workers": lambda v: isinstance(v, int) and 1 <= v <= 6,
    "thumb_quality": lambda v: isinstance(v, int) and 50 <= v <= 95,
    "cache_limit_mb": lambda v: isinstance(v, int) and 256 <= v <= 200_000,
    "scan_interval_min": lambda v: isinstance(v, int) and 0 <= v <= 1440,
}
USER_EDITABLE = set(_VALIDATORS)

FACE_DETECTION_VERSION = 1
FACE_DETAIL_MIN_SIDE = 960


def get_all(db) -> dict:
    out = dict(DEFAULTS)
    for r in db.all("SELECT key, value FROM settings"):
        import json
        if r["key"] in DEFAULTS:
            out[r["key"]] = json.loads(r["value"])
    return out


def get(db, key: str):
    return db.get_setting(key, DEFAULTS.get(key))


def validate(key: str, value) -> None:
    if key not in USER_EDITABLE:
        raise ValueError(f"setting '{key}' is not editable")
    if not _VALIDATORS[key](value):
        raise ValueError(f"invalid value for '{key}'")


def thresholds(db) -> dict:
    """Effective recognition thresholds, including calibration and auto-assign eligibility."""
    s = get_all(db)
    t = dict(MODES[s["recognition_mode"]])
    cal = s.get("calibration")
    t["calibrated"] = bool(cal)
    if cal and s["recognition_mode"] != "manual":
        key = "strict_threshold" if s["recognition_mode"] == "strict" else "balanced_threshold"
        if cal.get(key):
            # calibration can only make acceptance stricter than a sane floor
            t["accept"] = max(cal[key], 0.40 if s["recognition_mode"] == "strict" else 0.35)
    t["auto_enabled"] = bool(cal) and s["auto_assign"] and s["recognition_mode"] != "manual"
    t["mode"] = s["recognition_mode"]
    return t
