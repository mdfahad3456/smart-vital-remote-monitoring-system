"""Rule-based baseline: an ADAPTED subset of NEWS2 plus glucose and diastolic BP.

NEWS2 (Royal College of Physicians, 2017) also scores respiration rate, level of consciousness
and supplemental oxygen. Smart Vitals does not monitor those, so this is NOT NEWS2. It is used
(1) as the simple baseline the ML model must beat, and (2) as the safe fallback classifier if the
ML model is unavailable or fails.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _hr_score(v: float) -> int:
    if v <= 40:
        return 3
    if v <= 50:
        return 1
    if v <= 90:
        return 0
    if v <= 110:
        return 1
    if v <= 130:
        return 2
    return 3


def _spo2_score(v: float) -> int:
    if v <= 91:
        return 3
    if v <= 93:
        return 2
    if v <= 95:
        return 1
    return 0


def _sbp_score(v: float) -> int:
    if v <= 90:
        return 3
    if v <= 100:
        return 2
    if v <= 110:
        return 1
    if v <= 219:
        return 0
    return 3


def _temp_score(v: float) -> int:
    if v <= 35.0:
        return 3
    if v <= 36.0:
        return 1
    if v <= 38.0:
        return 0
    if v <= 39.0:
        return 1
    return 2


def _dbp_score(v: float) -> int:  # project extension (NICE NG136 severe hypertension)
    if v >= 120:
        return 3
    if v >= 110:
        return 2
    return 0


def _glucose_score(v: float) -> int:  # project extension (ADA hypoglycaemia levels; hyper = assumption)
    if v < 54 or v > 400:
        return 3
    if v < 70 or v > 250:
        return 2
    return 0


_SCORERS = {
    "heart_rate": _hr_score,
    "spo2": _spo2_score,
    "systolic_bp": _sbp_score,
    "temperature_c": _temp_score,
    "diastolic_bp": _dbp_score,
    "glucose_mg_dl": _glucose_score,
}


def score_reading(values: dict[str, float | None]) -> tuple[int, int]:
    """Return (aggregate score, highest single-parameter score)."""
    total, single = 0, 0
    for vital, fn in _SCORERS.items():
        v = values.get(vital)
        if v is None or (isinstance(v, float) and np.isnan(v)):
            continue
        s = fn(float(v))
        total += s
        single = max(single, s)
    return total, single


def classify_reading(values: dict[str, float | None]) -> int:
    """0 = NORMAL, 1 = WARNING, 2 = CRITICAL.

    Aggregate >= 7 -> CRITICAL (NEWS2 'high' band); aggregate 5-6 or any single parameter
    scoring 3 -> WARNING (NEWS2 'medium' and 'low-medium' bands); otherwise NORMAL.
    """
    total, single = score_reading(values)
    if total >= 7:
        return 2
    if total >= 5 or single >= 3:
        return 1
    return 0


def classify_frame(df: pd.DataFrame) -> np.ndarray:
    cols = [c for c in _SCORERS if c in df.columns]
    records = df[cols].to_dict("records")
    return np.array([classify_reading(r) for r in records], dtype=int)
