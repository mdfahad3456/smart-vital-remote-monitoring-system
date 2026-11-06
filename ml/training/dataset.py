"""Dataset construction: synthetic cohort -> data-quality filter -> engineered features.

Pipeline (identical logic to the live backend):
1. Generate the synthetic cohort and per-minute readings (smartvitals_core.generator).
2. Run every reading through the data-quality layer in time order (smartvitals_core.quality).
3. Keep only classifiable readings (VALID/LATE) for the clinical model; faults are handled upstream.
4. Compute features per patient with smartvitals_core.features.compute_features.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from smartvitals_core.features import compute_features
from smartvitals_core.generator import PatientProfile
from smartvitals_core.quality import CLASSIFIABLE, assess_reading, step_overrides_for
from smartvitals_core.vitals import VITALS


def _clean(v):
    return None if (v is None or (isinstance(v, float) and np.isnan(v))) else float(v)


def run_quality(df_patient: pd.DataFrame, glucose_enabled: bool, overrides: dict | None = None) -> tuple[list[str], list[dict]]:
    history: list[dict] = []
    statuses, details = [], []
    for rec in df_patient[list(VITALS)].to_dict("records"):
        values = {k: _clean(v) for k, v in rec.items()}
        q = assess_reading(values, history, glucose_enabled, max_step_overrides=overrides)
        statuses.append(q.status)
        details.append(q.detail)
        history.append({**values, "quality_status": q.status, "quality_detail": q.detail})
        if len(history) > 25:
            history.pop(0)
    return statuses, details


def build_dataset(profiles: list[PatientProfile], raw: pd.DataFrame) -> pd.DataFrame:
    """Return a frame with quality status for every reading and features for classifiable ones."""
    by_key = {p.patient_key: p for p in profiles}
    out = []
    for key, g in raw.groupby("patient_key", sort=False):
        p = by_key[key]
        g = g.sort_values("step").reset_index(drop=True)
        statuses, details = run_quality(g, p.glucose_monitored, step_overrides_for(p.conditions))
        g["quality_status"] = statuses
        g["quality_detail"] = [";".join(f"{k}={v}" for k, v in d.items()) for d in details]
        ok = g["quality_status"].isin(CLASSIFIABLE).to_numpy()
        feats = compute_features(g.loc[ok, list(VITALS)], p.recorded_baseline, p.context())
        feats.index = g.index[ok]
        g = g.join(feats.add_prefix("f_"))
        g["age"] = p.age
        g["conditions"] = ";".join(p.conditions)
        g["risk_category"] = p.risk_category
        out.append(g)
    return pd.concat(out, ignore_index=True)
