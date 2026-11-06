"""Alert-level evaluation: replay unseen TEST patients through the deployed decision + alert policy.

Reading-level metrics (train.py) say how often single readings are classified correctly. Clinicians
experience ALERTS, so this script measures what the brief cares about, using the same shared
functions the backend uses (quality, features, thresholds, hard limits, smartvitals_core.alerting):

* Critical-episode detection rate (a CRITICAL alert is open at some point during the episode,
  including one raised before the latent onset) and detection delay (minutes from onset).
* Warning-or-worse episode detection rate.
* False alerts per patient-day (alert raised with no latent deterioration within +/-20 minutes).
* Alerts raised on faulty sensor data (must be zero for clinical alerts from missing data).

Policies compared: rules only, default thresholds + hard limits only, ML only, and the deployed
policy (max(ML, thresholds), hard limits immediate), with persistence 1, 2 and 3.
Clinician behaviour is simulated: an open alert is resolved after 30 consecutive NORMAL
classifications. ALL DATA IS SYNTHETIC.

Run after train.py:  python ml/training/evaluate_alerting.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dataset import build_dataset  # noqa: E402
from train import SEED, predict_with_threshold  # noqa: E402

from smartvitals_core import alerting, rules  # noqa: E402
from smartvitals_core.features import FEATURE_NAMES  # noqa: E402
from smartvitals_core.generator import make_cohort, simulate_cohort  # noqa: E402
from smartvitals_core.vitals import DEFAULT_THRESHOLDS, VITALS, hard_limit_breaches, threshold_breaches  # noqa: E402

STEP_SECONDS = 60
RESOLVE_AFTER_NORMAL = 30
FALSE_ALERT_WINDOW = 20


def episodes(labels: np.ndarray, level: int) -> list[tuple[int, int]]:
    runs, start = [], None
    for i, v in enumerate(labels):
        if v >= level and start is None:
            start = i
        elif v < level and start is not None:
            runs.append((start, i - 1))
            start = None
    if start is not None:
        runs.append((start, len(labels) - 1))
    return runs


def replay(g: pd.DataFrame, final_cls: np.ndarray, hard: np.ndarray, persistence: int) -> tuple[list[dict], np.ndarray]:
    """Return alert events (CREATE/ESCALATE) and the open-alert severity after each step (0/1/2)."""
    st = alerting.PatientAlertState()
    events, normal_run = [], 0
    open_sev = np.zeros(len(g), dtype=int)
    for i in range(len(g)):
        c = final_cls[i]
        if c >= 0:  # unclassified readings (sensor problems) leave the counters untouched, as in the backend
            d = alerting.decide(st, int(c), bool(hard[i]), i * STEP_SECONDS, persistence=persistence, cooldown_s=15 * 60)
            alerting.apply(st, d)
            if d.action in (alerting.CREATE, alerting.ESCALATE):
                events.append({"step": i, "severity": d.severity, "action": d.action})
            normal_run = normal_run + 1 if c == 0 else 0
            if st.open_severity is not None and normal_run >= RESOLVE_AFTER_NORMAL:
                alerting.resolve(st, i * STEP_SECONDS)
        open_sev[i] = {None: 0, "WARNING": 1, "CRITICAL": 2}[st.open_severity]
    return events, open_sev


def score(g: pd.DataFrame, events: list[dict], open_sev: np.ndarray) -> dict:
    """An episode counts as detected if an alert of the right level is OPEN at some point during it
    (including one raised early, before the latent label crossed the threshold)."""
    lab = g["label"].to_numpy()
    crit_eps, any_eps = episodes(lab, 2), episodes(lab, 1)
    det_c, delays, early = 0, [], 0
    for s, e in crit_eps:
        window = open_sev[s : e + 6]
        hit = np.flatnonzero(window == 2)
        if hit.size:
            det_c += 1
            delays.append(int(hit[0]))
            if hit[0] == 0 and s > 0 and open_sev[s - 1] == 2:
                early += 1
    det_a = sum(1 for s, e in any_eps if (open_sev[s : e + 6] >= 1).any())
    false = 0
    for e in events:
        lo, hi = max(0, e["step"] - FALSE_ALERT_WINDOW), e["step"] + FALSE_ALERT_WINDOW
        if lab[lo : hi + 1].max() == 0:
            false += 1
    on_fault = sum(1 for e in events if g["fault"].iloc[e["step"]] != "" and g["quality_status"].iloc[e["step"]] != "VALID")
    return {"crit_eps": len(crit_eps), "crit_detected": det_c, "delays": delays, "early": early, "any_eps": len(any_eps), "any_detected": det_a, "alerts": len(events), "false": false, "on_fault": on_fault}


def main() -> None:
    metrics = json.loads((ROOT / "ml" / "reports" / "metrics.json").read_text())
    test_keys = set(metrics["split"]["test_patient_keys"])
    n_patients, n_steps = metrics["dataset"]["patients"], metrics["dataset"]["steps_per_patient"]
    bundle = joblib.load(ROOT / "ml" / "models" / "smartvitals_classifier.joblib")
    model, thr = bundle["model"], bundle["critical_threshold"]

    profiles = make_cohort(n_patients, SEED)
    test_profiles = [p for p in profiles if p.patient_key in test_keys]
    raw = simulate_cohort(profiles, n_steps, SEED)  # identical to training data (same seed)
    raw = raw[raw["patient_key"].isin(test_keys)]
    ds = build_dataset(test_profiles, raw)
    feat_cols = [f"f_{c}" for c in FEATURE_NAMES]

    policies = {
        "rules_only_p2": ("rules", 2),
        "thresholds_and_hard_limits_only_p2": ("thr", 2),
        "ml_only_p2": ("ml", 2),
        "deployed_p1": ("deployed", 1),
        "deployed_p2": ("deployed", 2),
        "deployed_p3": ("deployed", 3),
    }
    agg = {k: {"crit_eps": 0, "crit_detected": 0, "delays": [], "early": 0, "any_eps": 0, "any_detected": 0, "alerts": 0, "false": 0, "on_fault": 0} for k in policies}
    by_key = {p.patient_key: p for p in test_profiles}
    for key, g in ds.groupby("patient_key", sort=False):
        g = g.sort_values("step").reset_index(drop=True)
        p = by_key[key]
        thresholds = {v: t for v, t in DEFAULT_THRESHOLDS.items() if p.glucose_monitored or v != "glucose_mg_dl"}
        classifiable = g["quality_status"].isin(["VALID", "LATE"]).to_numpy()
        missing = (g["quality_status"] == "MISSING").to_numpy()
        vals = g[list(VITALS)].astype(float)
        if not p.glucose_monitored:
            vals["glucose_mg_dl"] = np.nan
        recs = [{k: (None if np.isnan(v) else v) for k, v in r.items()} for r in vals.to_dict("records")]
        hard = np.array([bool(hard_limit_breaches(r)) for r in recs])
        thr_cls = np.array([threshold_breaches(r, thresholds)[0] for r in recs])
        rule_cls = np.array([rules.classify_reading(r) for r in recs])
        ml_cls = np.full(len(g), -1)
        X = g.loc[classifiable, feat_cols].to_numpy(dtype=float)
        ml_cls[classifiable] = predict_with_threshold(model.predict_proba(X), thr)
        for name, (kind, pers) in policies.items():
            if kind == "rules":
                final = np.where(classifiable, rule_cls, -1)
                hh = np.zeros(len(g), bool)
            elif kind == "thr":
                final = np.where(classifiable, np.maximum(thr_cls, np.where(hard, 2, 0)), -1)
                final = np.where(missing & hard, 2, final)
                hh = hard & (classifiable | missing)
            elif kind == "ml":
                final = ml_cls.copy()
                hh = np.zeros(len(g), bool)
            else:
                final = np.where(classifiable, np.maximum(ml_cls, thr_cls), -1)
                final = np.where(hard & classifiable, 2, final)
                final = np.where(missing & hard, 2, final)
                hh = hard & (classifiable | missing)
            r = score(g, *replay(g, final, hh, pers))
            for k in agg[name]:
                agg[name][k] = agg[name][k] + r[k] if k != "delays" else agg[name][k] + r[k]

    patient_days = len(test_keys) * n_steps / 1440
    out = {"test_patients": len(test_keys), "patient_days": patient_days, "resolve_after_normal_steps": RESOLVE_AFTER_NORMAL, "policies": {}}
    for name, a in agg.items():
        d = np.array(a["delays"]) if a["delays"] else np.array([np.nan])
        out["policies"][name] = {
            "critical_episodes": a["crit_eps"],
            "critical_episodes_detected": a["crit_detected"],
            "critical_episode_detection_rate": round(a["crit_detected"] / max(a["crit_eps"], 1), 4),
            "critical_alert_already_open_at_onset": a["early"],
            "median_detection_delay_min": float(np.nanmedian(d)),
            "p90_detection_delay_min": float(np.nanpercentile(d, 90)),
            "warning_or_worse_episodes": a["any_eps"],
            "warning_or_worse_episode_detection_rate": round(a["any_detected"] / max(a["any_eps"], 1), 4),
            "alerts_raised": a["alerts"],
            "false_alerts": a["false"],
            "false_alerts_per_patient_day": round(a["false"] / patient_days, 3),
            "alerts_on_faulty_readings": a["on_fault"],
        }
    path = ROOT / "ml" / "reports" / "alert_evaluation.json"
    path.write_text(json.dumps(out, indent=2))
    lines = [
        "| Policy | Critical episodes detected | Alert open before onset | Median delay (min) | P90 delay (min) | Warning+ episodes detected | Alerts | False alerts / patient-day | Alerts on faulty data |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, r in out["policies"].items():
        lines.append(
            f"| {name} | {r['critical_episodes_detected']}/{r['critical_episodes']} ({r['critical_episode_detection_rate']:.1%}) | {r['critical_alert_already_open_at_onset']} | {r['median_detection_delay_min']:.0f} | {r['p90_detection_delay_min']:.0f} | {r['warning_or_worse_episode_detection_rate']:.1%} | {r['alerts_raised']} | {r['false_alerts_per_patient_day']:.2f} | {r['alerts_on_faulty_readings']} |"
        )
    (ROOT / "ml" / "reports" / "alert_evaluation.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
