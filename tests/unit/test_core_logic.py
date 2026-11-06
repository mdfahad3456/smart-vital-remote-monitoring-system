"""Unit tests for shared domain logic (no database)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from smartvitals_core import alerting, rules
from smartvitals_core.features import FEATURE_NAMES, HISTORY_WINDOW, compute_features
from smartvitals_core.generator import make_cohort, simulate_patient
from smartvitals_core.quality import assess_reading
from smartvitals_core.risk import assess, risk_category
from smartvitals_core.vitals import DEFAULT_THRESHOLDS, hard_limit_breaches, threshold_breaches

OK = {"heart_rate": 72, "spo2": 97, "systolic_bp": 125, "diastolic_bp": 80, "temperature_c": 36.8}


def hist(values, n=5, status="VALID"):
    return [{**values, "quality_status": status, "quality_detail": {}} for _ in range(n)]


def test_quality_valid():
    """TC-U01 | Valid reading passes data-quality checks | Input: plausible vitals with clean history | Expected: VALID"""
    assert assess_reading(OK, hist(OK), False).status == "VALID"


def test_quality_missing_not_critical():
    """TC-U02 | Missing value is MISSING, never classifiable | Input: SpO2 = None | Expected: MISSING, not classifiable"""
    q = assess_reading({**OK, "spo2": None}, hist(OK), False)
    assert q.status == "MISSING" and q.detail["missing"] == ["spo2"] and not q.classifiable


def test_quality_glucose_required_for_diabetic():
    """TC-U03 | Glucose required only when monitored | Input: no glucose, glucose_enabled True/False | Expected: MISSING / VALID"""
    assert assess_reading(OK, [], True).status == "MISSING"
    assert assess_reading(OK, [], False).status == "VALID"


@pytest.mark.parametrize("bad", [{"spo2": 105}, {"temperature_c": 45.0}, {"heart_rate": 300}, {"diastolic_bp": 130, "systolic_bp": 120}])
def test_quality_invalid(bad):
    """TC-U04 | Physically impossible values are INVALID | Input: SpO2 105 / temp 45 / HR 300 / DBP>=SBP | Expected: INVALID"""
    assert assess_reading({**OK, **bad}, hist(OK), False).status == "INVALID"


def test_quality_spike_artefact_then_confirmed():
    """TC-U05 | Isolated spike is a suspected artefact; a persisting change is confirmed | Input: SpO2 97 -> 84 -> 85 | Expected: SUSPECT_ARTEFACT then VALID (confirmed_step_change)"""
    h = hist(OK)
    q1 = assess_reading({**OK, "spo2": 84}, h, False)
    assert q1.status == "SUSPECT_ARTEFACT" and q1.detail["artefact"] == ["spo2"]
    h.append({**OK, "spo2": 84, "quality_status": q1.status, "quality_detail": q1.detail})
    q2 = assess_reading({**OK, "spo2": 85}, h, False)
    assert q2.status == "VALID" and q2.detail["confirmed_step_change"] == ["spo2"]


def test_quality_flatline():
    """TC-U06 | Frozen sensor (flatline) detected | Input: identical HR for 10 readings | Expected: SUSPECT_ARTEFACT (flatline)"""
    h = [{**OK, "heart_rate": 70, "spo2": 96 + (i % 2), "systolic_bp": 120 + i, "diastolic_bp": 80 + (i % 3), "temperature_c": 36.5 + i / 100, "quality_status": "VALID"} for i in range(9)]
    q = assess_reading({**OK, "heart_rate": 70, "systolic_bp": 130, "temperature_c": 36.6}, h, False)
    assert q.status == "SUSPECT_ARTEFACT" and "heart_rate" in q.detail["flatline"]


def test_quality_late_and_future():
    """TC-U07 | Delayed and future timestamps | Input: 10 min late; 10 min in future | Expected: LATE; INVALID"""
    now = datetime.now(timezone.utc)
    assert assess_reading(OK, [], False, measured_at=now - timedelta(minutes=10), received_at=now).status == "LATE"
    assert assess_reading(OK, [], False, measured_at=now + timedelta(minutes=10), received_at=now).status == "INVALID"


def test_quality_af_tolerance():
    """TC-U08 | Patient-aware artefact tolerance for atrial fibrillation | Input: HR jump 72 -> 122 | Expected: artefact without override, VALID with AF override"""
    assert assess_reading({**OK, "heart_rate": 122}, hist(OK), False).status == "SUSPECT_ARTEFACT"
    assert assess_reading({**OK, "heart_rate": 122}, hist(OK), False, max_step_overrides={"heart_rate": 60}).status == "VALID"


def test_rules_baseline():
    """TC-U09 | Adapted NEWS2 rule classification | Input: normal; single SpO2 91; multi-parameter deterioration | Expected: NORMAL, WARNING, CRITICAL"""
    assert rules.classify_reading(OK) == 0
    assert rules.classify_reading({**OK, "spo2": 91}) == 1
    assert rules.classify_reading({**OK, "spo2": 90, "heart_rate": 135, "temperature_c": 39.5}) == 2


def test_thresholds_and_hard_limits():
    """TC-U10 | Default thresholds and hard safety limits | Input: SBP 185; SpO2 89; SpO2 82 | Expected: WARNING; CRITICAL; hard limit on SpO2"""
    assert threshold_breaches({**OK, "systolic_bp": 185}, DEFAULT_THRESHOLDS)[0] == 1
    assert threshold_breaches({**OK, "spo2": 89}, DEFAULT_THRESHOLDS)[0] == 2
    assert hard_limit_breaches({**OK, "spo2": 82}) == ["spo2"]
    assert hard_limit_breaches(OK) == []


def test_risk_categories():
    """TC-U11 | Risk category from conditions, age and admissions | Input: HTN age 40; HTN+T2DM age 60; AF+T1DM age 75 2 admissions | Expected: LOW, MEDIUM, HIGH"""
    assert assess(["HTN"], 40, 0) == (1, "LOW")
    assert assess(["HTN", "T2DM"], 60, 0)[1] == "MEDIUM"
    assert assess(["AF", "T1DM"], 75, 2)[1] == "HIGH"
    assert risk_category(5) == "HIGH"
    with pytest.raises(ValueError):
        assess(["XYZ"], 50, 0)


def test_features_online_equals_offline():
    """TC-U12 | Live features equal training features | Input: 200 synthetic readings; window of last 10 + current | Expected: identical feature row"""
    p = make_cohort(1, 7)[0]
    df = simulate_patient(p, 200, 3)
    df = df.dropna(subset=["heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature_c"]).reset_index(drop=True)
    cols = ["heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature_c", "glucose_mg_dl"]
    offline = compute_features(df[cols], p.recorded_baseline, p.context())
    for i in (50, 120, len(df) - 1):
        online = compute_features(df[cols].iloc[i - HISTORY_WINDOW : i + 1], p.recorded_baseline, p.context()).iloc[-1]
        np.testing.assert_allclose(online[FEATURE_NAMES].to_numpy(float), offline.iloc[i][FEATURE_NAMES].to_numpy(float), rtol=1e-9, atol=1e-9)


def test_feature_slope():
    """TC-U13 | Trend feature measures slope per reading | Input: HR rising 2 bpm per reading | Expected: slope 2.0"""
    df = pd.DataFrame({"heart_rate": np.arange(60, 84, 2.0), "spo2": 97.0, "systolic_bp": 120.0, "diastolic_bp": 80.0, "temperature_c": 36.7, "glucose_mg_dl": np.nan})
    f = compute_features(df, {"heart_rate": 70}, {})
    assert f["heart_rate_slope10"].iloc[-1] == pytest.approx(2.0)


def test_alert_policy_persistence_and_hard_limit():
    """TC-U14 | Persistence rule with hard-limit bypass | Input: CRITICAL x2 (persistence 2); single hard-limit CRITICAL | Expected: no alert then CREATE; immediate CREATE"""
    st = alerting.PatientAlertState()
    assert alerting.decide(st, 2, False, 0).action == alerting.NONE
    d = alerting.decide(st, 2, False, 5)
    assert (d.action, d.severity) == (alerting.CREATE, "CRITICAL")
    st2 = alerting.PatientAlertState()
    assert alerting.decide(st2, 2, True, 0).action == alerting.CREATE


def test_alert_policy_dedup_escalate_cooldown():
    """TC-U15 | De-duplication, escalation and cooldown | Input: warnings, then criticals, then resolve and new warning/critical | Expected: CREATE W, UPDATE, ESCALATE, SUPPRESSED warning, CREATE critical"""
    st = alerting.PatientAlertState()
    alerting.decide(st, 1, False, 0)
    d = alerting.decide(st, 1, False, 5)
    alerting.apply(st, d)
    assert (d.action, d.severity) == (alerting.CREATE, "WARNING")
    assert alerting.decide(st, 1, False, 10).action == alerting.UPDATE
    alerting.decide(st, 2, False, 15)
    d = alerting.decide(st, 2, False, 20)
    alerting.apply(st, d)
    assert d.action == alerting.ESCALATE and st.open_severity == "CRITICAL"
    alerting.resolve(st, 30)
    st.consecutive_warning_or_above = st.consecutive_critical = 0
    alerting.decide(st, 1, False, 40)
    assert alerting.decide(st, 1, False, 45, cooldown_s=900).action == alerting.SUPPRESSED
    st.consecutive_critical = 0
    alerting.decide(st, 2, False, 50)
    assert alerting.decide(st, 2, False, 55, cooldown_s=900).action == alerting.CREATE


def test_generator_deterministic_and_synthetic_labels():
    """TC-U16 | Synthetic generator is reproducible and labels all classes | Input: same seed twice; 3 days | Expected: identical frames; NORMAL/WARNING/CRITICAL present; glucose only for diabetics"""
    p = make_cohort(5, 11)
    a = simulate_patient(p[0], 500, 1)
    b = simulate_patient(p[0], 500, 1)
    pd.testing.assert_frame_equal(a, b)
    big = pd.concat([simulate_patient(x, 4320, i) for i, x in enumerate(p)])
    assert set(big["label"].unique()) == {0, 1, 2}
    for x in p:
        g = simulate_patient(x, 50, 2)
        if x.glucose_monitored:
            assert g["glucose_mg_dl"].notna().any()
        else:
            assert g["glucose_mg_dl"].isna().all()
