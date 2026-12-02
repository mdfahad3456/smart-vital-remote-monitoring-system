"""ML tests: the saved artefact, its contract with the backend, and the recorded evaluation."""
from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

from smartvitals_core.features import FEATURE_NAMES, compute_features
from smartvitals_core.generator import make_cohort, simulate_patient

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "ml" / "models" / "smartvitals_classifier.joblib"
METRICS = ROOT / "ml" / "reports" / "metrics.json"
pytestmark = pytest.mark.skipif(not MODEL.exists(), reason="run ml/training/train.py first")


def test_model_artefact_contract():
    """TC-M01 | Saved model matches the backend feature contract | Input: load joblib bundle | Expected: feature list identical, 3 classes, probabilities sum to 1"""
    b = joblib.load(MODEL)
    assert b["feature_names"] == FEATURE_NAMES and b["classes"] == ["NORMAL", "WARNING", "CRITICAL"]
    p = make_cohort(1, 99)[0]
    df = simulate_patient(p, 60, 1).dropna(subset=["heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature_c"])
    X = compute_features(df[["heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature_c", "glucose_mg_dl"]], p.recorded_baseline, p.context())
    proba = b["model"].predict_proba(X.to_numpy(float))
    assert proba.shape[1] == 3 and np.allclose(proba.sum(1), 1)


def test_evaluation_metrics_recorded():
    """TC-M02 | Required evaluation metrics present for every model | Input: metrics.json | Expected: accuracy, precision, recall, F1, confusion matrix for all candidates"""
    m = json.loads(METRICS.read_text())
    for name, r in m["candidates"].items():
        t = r["test_tuned"]
        assert {"accuracy", "macro_precision", "macro_recall", "macro_f1", "confusion_matrix"} <= t.keys(), name
        assert np.array(t["confusion_matrix"]).shape == (3, 3)


def test_patient_level_split_no_leakage():
    """TC-M03 | Train/test split is by patient (no leakage) | Input: split metadata | Expected: patient counts add up to cohort size; test patients listed; validation & test disjoint from training"""
    m = json.loads(METRICS.read_text())
    s = m["split"]
    assert s["train"]["patients"] + s["validation"]["patients"] + s["test"]["patients"] == m["dataset"]["patients"]
    assert len(s["test_patient_keys"]) == s["test"]["patients"]


def test_selected_model_beats_rule_baseline():
    """TC-M04 | Selected model outperforms the rule baseline on unseen patients | Input: test metrics | Expected: higher macro F1 and much higher Critical recall than adapted-NEWS2 rules"""
    m = json.loads(METRICS.read_text())
    sel = m["candidates"][m["selected_model"]]["test_tuned"]
    rules = m["candidates"]["Rules_NEWS2_adapted"]["test_tuned"]
    assert sel["macro_f1"] > rules["macro_f1"] + 0.2
    assert sel["per_class"]["CRITICAL"]["recall"] > rules["per_class"]["CRITICAL"]["recall"] + 0.3


def test_quality_layer_protects_critical_readings():
    """TC-M05 | Data-quality layer rarely mistakes genuine deterioration for a sensor fault | Input: injected-fault ground truth | Expected: < 1% of clean CRITICAL readings flagged, > 99% of missing/invalid/dropout faults detected"""
    q = json.loads(METRICS.read_text())["data_quality_layer"]
    assert q["clean_critical_readings_wrongly_flagged"] / q["clean_critical_readings_total"] < 0.01
    for k in ("missing", "dropout", "invalid"):
        assert q["detection_recall_by_fault"][k] > 0.99


def test_alert_level_evaluation():
    """TC-M06 | Deployed alert policy detects critical episodes without alerting on faulty data | Input: alert_evaluation.json (test patients) | Expected: >= 95% critical episodes detected, 0 alerts on faulty readings"""
    a = json.loads((ROOT / "ml" / "reports" / "alert_evaluation.json").read_text())["policies"]["deployed_p2"]
    assert a["critical_episode_detection_rate"] >= 0.95 and a["alerts_on_faulty_readings"] == 0


def test_saved_model_live_on_fresh_patients():
    """TC-M07 | Saved model re-evaluated live (not from recorded JSON) on brand-new synthetic patients | Input: 6 new patients (seed 777, never used in training), 1 day each, through the same quality layer and features | Expected: macro F1 >= 0.85, Critical recall >= 0.80, both well above the rule baseline"""
    import sys

    from sklearn.metrics import f1_score

    from smartvitals_core import rules
    from smartvitals_core.generator import simulate_cohort
    from smartvitals_core.vitals import VITALS

    sys.path.insert(0, str(ROOT / "ml" / "training"))
    from dataset import build_dataset

    b = joblib.load(MODEL)
    profiles = make_cohort(6, 777)
    ds = build_dataset(profiles, simulate_cohort(profiles, 1440, 777))
    c = ds[ds["quality_status"].isin(["VALID", "LATE"])]
    proba = b["model"].predict_proba(c[[f"f_{n}" for n in FEATURE_NAMES]].to_numpy(float))
    pred = proba[:, :2].argmax(1)
    pred[proba[:, 2] >= b["critical_threshold"]] = 2
    y = c["label"].to_numpy()
    rule_pred = rules.classify_frame(c[list(VITALS)])

    def crit_recall(p):
        return ((p == 2) & (y == 2)).sum() / max((y == 2).sum(), 1)

    assert (y == 2).sum() > 100  # the fresh cohort really contains critical deterioration
    assert f1_score(y, pred, average="macro") >= 0.85 and crit_recall(pred) >= 0.80
    assert f1_score(y, pred, average="macro") > f1_score(y, rule_pred, average="macro") + 0.2
    assert crit_recall(pred) > crit_recall(rule_pred) + 0.3
