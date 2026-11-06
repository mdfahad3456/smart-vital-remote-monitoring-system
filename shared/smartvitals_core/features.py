"""Feature engineering shared by training and live inference.

The SAME function, ``compute_features``, is used offline (over a patient's whole valid sequence)
and online (over the last ``HISTORY_WINDOW`` valid readings plus the current one). Because every
window feature only looks back at most ``HISTORY_WINDOW`` readings, the last row computed online
is identical to the row computed offline. A unit test checks this.

Windows are defined in READING STEPS (not seconds). The simulator's scenarios are also written in
steps, so the reading interval only changes how fast the scenario plays in wall-clock time.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .vitals import VITALS

MEAN_WINDOW = 5
SLOPE_WINDOW = 10
STD_WINDOW = 10
HISTORY_WINDOW = 10  # previous valid readings needed online (current reading is added to these)
NON_DIABETIC_GLUCOSE = 100.0  # neutral filler when glucose is not monitored (flagged by glucose_monitored=0)

STD_VITALS = ("heart_rate", "spo2")
CONTEXT_FEATURES = ("age", "n_conditions", "has_htn", "has_diabetes", "has_af", "risk_score", "glucose_monitored")


def _vital_feature_names(v: str) -> list[str]:
    names = [v, f"{v}_delta", f"{v}_mean{MEAN_WINDOW}", f"{v}_slope{SLOPE_WINDOW}"]
    if v in STD_VITALS:
        names.append(f"{v}_std{STD_WINDOW}")
    return names


FEATURE_GROUPS: dict[str, list[str]] = {v: _vital_feature_names(v) for v in VITALS}
FEATURE_NAMES: list[str] = [n for v in VITALS for n in FEATURE_GROUPS[v]] + list(CONTEXT_FEATURES)
# Features expressed relative to the patient's own baseline (used by the Isolation Forest).
DELTA_FEATURES: list[str] = [f"{v}_delta" for v in VITALS] + [f"{v}_slope{SLOPE_WINDOW}" for v in VITALS] + [
    f"{v}_std{STD_WINDOW}" for v in STD_VITALS
]


def _rolling_slope(y: np.ndarray, w: int) -> np.ndarray:
    """Least-squares slope (units per step) over the last ``w`` points, partial windows allowed (n >= 3)."""
    n = len(y)
    out = np.zeros(n, dtype=float)
    if n == 0:
        return out
    if n >= w:
        x = np.arange(w, dtype=float)
        wts = (x - x.mean()) / ((x - x.mean()) ** 2).sum()
        out[w - 1 :] = np.convolve(y, wts[::-1], mode="valid")
    for i in range(min(w - 1, n)):
        m = i + 1
        if m >= 3:
            x = np.arange(m, dtype=float)
            xc = x - x.mean()
            out[i] = float((xc * y[:m]).sum() / (xc**2).sum())
    return out


def compute_features(df: pd.DataFrame, baseline: dict[str, float], context: dict[str, float]) -> pd.DataFrame:
    """Compute model features for every row of ``df``.

    ``df`` must contain only classifiable (VALID/LATE) readings of ONE patient, oldest first, with
    columns for each vital. ``baseline`` holds the patient's enrolment baseline per vital.
    ``context`` holds the CONTEXT_FEATURES values.
    """
    df = df.reset_index(drop=True)
    glucose_monitored = float(context.get("glucose_monitored", 0.0))
    out: dict[str, np.ndarray] = {}
    for v in VITALS:
        if v == "glucose_mg_dl" and not glucose_monitored:
            y = np.full(len(df), NON_DIABETIC_GLUCOSE)
            base = NON_DIABETIC_GLUCOSE
        else:
            y = df[v].astype(float).to_numpy()
            base = float(baseline.get(v, np.nan))
            if np.isnan(base):
                base = float(np.nanmedian(y)) if len(y) else 0.0
        s = pd.Series(y)
        out[v] = y
        out[f"{v}_delta"] = y - base
        out[f"{v}_mean{MEAN_WINDOW}"] = s.rolling(MEAN_WINDOW, min_periods=1).mean().to_numpy()
        out[f"{v}_slope{SLOPE_WINDOW}"] = _rolling_slope(y, SLOPE_WINDOW)
        if v in STD_VITALS:
            out[f"{v}_std{STD_WINDOW}"] = s.rolling(STD_WINDOW, min_periods=2).std().fillna(0.0).to_numpy()
    for c in CONTEXT_FEATURES:
        out[c] = np.full(len(df), float(context.get(c, 0.0)))
    return pd.DataFrame(out)[FEATURE_NAMES]


def neutralise_group(row: pd.DataFrame, vital: str, baseline: dict[str, float], glucose_monitored: bool) -> pd.DataFrame:
    """Return a copy of a single-row feature frame where one vital is set to the patient's baseline.

    Used for occlusion-style explanations: how much does the predicted-class probability fall if
    this vital looked exactly like the patient's normal?
    """
    r = row.copy()
    base = NON_DIABETIC_GLUCOSE if (vital == "glucose_mg_dl" and not glucose_monitored) else float(baseline.get(vital, 0.0))
    r[vital] = base
    r[f"{vital}_delta"] = 0.0
    r[f"{vital}_mean{MEAN_WINDOW}"] = base
    r[f"{vital}_slope{SLOPE_WINDOW}"] = 0.0
    if vital in STD_VITALS:
        r[f"{vital}_std{STD_WINDOW}"] = {"heart_rate": 2.5, "spo2": 0.8}[vital]
    return r
