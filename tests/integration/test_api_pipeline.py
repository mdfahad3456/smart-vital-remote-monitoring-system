"""Integration tests: API + database + ML model + alert service (end-to-end through HTTP)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from conftest import CRITICAL_VITALS, WARNING_VITALS, Feeder, login, patients_of
from sqlalchemy import func, select

from app.models import Alert, Prediction, SensorReading


def test_health(client):
    """TC-I01 | Health endpoint reports database and model | Input: GET /health | Expected: database true, model loaded, disclaimer"""
    h = client.get("/api/v1/health").json()
    assert h["database"] and h["model_loaded"] and "SYNTHETIC" in h["disclaimer"]


def test_create_patient_risk_and_config(client, tokens):
    """TC-I02 | Patient creation with automatic risk category | Input: admin creates T1DM+AF patient age 72, 2 admissions | Expected: 201, HIGH risk, glucose thresholds, device provisioned"""
    clin = client.get("/api/v1/clinicians", headers=tokens["admin"]).json()[0]
    r = client.post(
        "/api/v1/patients",
        headers=tokens["admin"],
        json={"synthetic_name": "Test Person", "age": 72, "sex": "F", "condition_codes": ["T1DM", "AF"], "prior_admissions_12m": 2, "assigned_clinician_id": clin["id"]},
    )
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["risk_category"] == "HIGH" and p["glucose_enabled"] and p["device_serial"] and len(p["device_key"]) == 40
    thr = client.get(f"/api/v1/patients/{p['id']}/thresholds", headers=tokens["admin"]).json()
    assert {t["vital"] for t in thr} == {"HR", "SPO2", "SBP", "DBP", "TEMP", "GLUCOSE"}


def test_create_patient_validation(client, tokens):
    """TC-I03 | Invalid patient data rejected | Input: age 10; unknown condition 'XYZ' | Expected: 422 for both"""
    assert client.post("/api/v1/patients", headers=tokens["admin"], json={"synthetic_name": "Kid", "age": 10, "condition_codes": ["HTN"]}).status_code == 422
    assert client.post("/api/v1/patients", headers=tokens["admin"], json={"synthetic_name": "X Y", "age": 40, "condition_codes": ["XYZ"]}).status_code == 422


def test_patient_assignment_moves_access(client, tokens, okafor_patient):
    """TC-I04 | Re-assigning a patient changes who can access it | Input: admin assigns Okafor's patient to Patel | Expected: Patel 200, Okafor 403"""
    patel = client.get("/api/v1/auth/me", headers=tokens["dr.patel"]).json()
    pid = okafor_patient["id"]
    assert client.get(f"/api/v1/patients/{pid}", headers=tokens["dr.patel"]).status_code == 403
    r = client.put(f"/api/v1/patients/{pid}/assignment", headers=tokens["admin"], json={"clinician_id": patel["clinician_id"]})
    assert r.status_code == 200 and r.json()["assigned_clinician"]["full_name"] == "Dr Anika Patel"
    assert client.get(f"/api/v1/patients/{pid}", headers=tokens["dr.patel"]).status_code == 200
    assert client.get(f"/api/v1/patients/{pid}", headers=tokens["dr.okafor"]).status_code == 403


def test_ingest_normal_reading(client, patel_patient):
    """TC-I05 | Sensor data ingestion of a normal reading | Input: reading at patient baseline | Expected: STORED, VALID, NORMAL by ML, no alert"""
    f = Feeder(client, patel_patient)
    r = f.send(f.normal())
    assert r.status_code == 200, r.text
    res = r.json()["results"][0]
    assert (res["status"], res["quality_status"], res["classification"], res["source"]) == ("STORED", "VALID", "NORMAL", "ML")
    assert res["alert_action"] == "NONE"


def test_warning_reading_and_alert(client, patel_patient, tokens):
    """TC-I06 | Warning readings create a WARNING alert after persistence | Input: SBP 186/104 twice | Expected: WARNING classification; 1st no alert, 2nd CREATE WARNING"""
    f = Feeder(client, patel_patient)
    out = f.send(f.normal(**WARNING_VITALS), f.normal(**WARNING_VITALS)).json()["results"]
    assert [o["classification"] for o in out] == ["WARNING", "WARNING"]
    assert [o["alert_action"] for o in out] == ["NONE", "CREATE"]
    alerts = client.get("/api/v1/alerts", headers=tokens["dr.patel"], params={"status": "ACTIVE"}).json()
    assert alerts[0]["severity"] == "WARNING" and alerts[0]["alert_type"] == "CLINICAL"


def test_critical_alert_content(client, patel_patient, tokens, db):
    """TC-I07 | Critical readings automatically generate a complete alert | Input: 2 critical readings (HR 138, SpO2 88, BP 86/50, T 39.6) | Expected: CRITICAL alert with patient ID, vitals, timestamp, assigned clinician; stored in DB"""
    f = Feeder(client, patel_patient)
    out = f.send(f.normal(**CRITICAL_VITALS), f.normal(**CRITICAL_VITALS)).json()["results"]
    assert [o["classification"] for o in out] == ["CRITICAL", "CRITICAL"]
    assert out[1]["alert_action"] == "CREATE"
    a = client.get("/api/v1/alerts", headers=tokens["dr.patel"], params={"severity": "CRITICAL"}).json()[0]
    assert a["patient_id"] == patel_patient["id"] and a["patient_mrn"] == "SV-0001"
    assert a["vitals_snapshot"]["spo2"] == 88 and a["vitals_snapshot"]["heart_rate"] == 138
    assert a["measured_at"] and a["clinician_name"] == "Dr Anika Patel" and a["status"] == "OPEN"
    assert db.scalar(select(func.count(Alert.id)).where(Alert.severity == "CRITICAL")) == 1


def test_hard_limit_bypasses_persistence(client, patel_patient):
    """TC-I08 | Hard safety limit raises CRITICAL immediately | Input: one reading with SpO2 82 | Expected: CRITICAL, source HARD_LIMIT, alert CREATE on first reading"""
    f = Feeder(client, patel_patient)
    res = f.send(f.normal(spo2=82)).json()["results"][0]
    assert (res["classification"], res["source"], res["alert_action"]) == ("CRITICAL", "HARD_LIMIT", "CREATE")


def test_duplicate_alert_suppression_and_escalation(client, patel_patient, tokens):
    """TC-I09 | Repeated triggers do not flood clinicians; warning escalates to critical | Input: 2 warning then 6 critical readings | Expected: exactly 1 alert, escalated to CRITICAL, occurrence_count > 1"""
    f = Feeder(client, patel_patient)
    f.send(*[f.normal(**WARNING_VITALS)] * 2)
    out = f.send(*[f.normal(**CRITICAL_VITALS)] * 6).json()["results"]
    assert "ESCALATE" in [o["alert_action"] for o in out]
    alerts = client.get("/api/v1/alerts", headers=tokens["dr.patel"]).json()
    clinical = [a for a in alerts if a["alert_type"] == "CLINICAL"]
    assert len(clinical) == 1 and clinical[0]["severity"] == "CRITICAL" and clinical[0]["occurrence_count"] >= 5
    detail = client.get(f"/api/v1/alerts/{clinical[0]['id']}", headers=tokens["dr.patel"]).json()
    assert [e["event_type"] for e in detail["events"]] == ["CREATED", "ESCALATED"]


def test_missing_readings_not_critical_and_technical_alert(client, patel_patient, tokens, db):
    """TC-I10 | Missing sensor data is never classified Critical; sustained loss raises a TECHNICAL alert | Input: 6 readings with all vitals missing | Expected: MISSING, no classification, no clinical alert, 1 TECHNICAL alert"""
    f = Feeder(client, patel_patient)
    empty = {k: None for k in ("heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature_c", "glucose_mg_dl")}
    out = f.send(*[empty] * 6).json()["results"]
    assert all(o["quality_status"] == "MISSING" and o.get("classification") is None for o in out)
    assert db.scalar(select(func.count(Prediction.id))) == 0
    alerts = client.get("/api/v1/alerts", headers=tokens["dr.patel"]).json()
    assert [a["alert_type"] for a in alerts] == ["TECHNICAL"] and alerts[0]["reason_code"] == "DATA_QUALITY"
    # valid data resumes -> technical alert auto-resolves
    f.send(f.normal())
    assert client.get("/api/v1/alerts", headers=tokens["dr.patel"], params={"status": "ACTIVE"}).json() == []


def test_partial_missing_with_hard_limit(client, patel_patient):
    """TC-I11 | Missing values never cause Critical, but present dangerous values still alert | Input: temp missing + SpO2 80 | Expected: MISSING, CRITICAL via HARD_LIMIT on SpO2 only"""
    f = Feeder(client, patel_patient)
    res = f.send(f.normal(temperature_c=None, spo2=80)).json()["results"][0]
    assert (res["quality_status"], res["classification"], res["source"]) == ("MISSING", "CRITICAL", "HARD_LIMIT")


def test_artefact_not_alerted(client, patel_patient, tokens):
    """TC-I12 | Sensor artefact distinguished from deterioration | Input: 5 normal readings, then one SpO2 70 spike, then normal | Expected: spike SUSPECT_ARTEFACT, not classified, no alert"""
    f = Feeder(client, patel_patient)
    f.send(*[f.normal()] * 5)
    out = f.send(f.normal(spo2=70), f.normal()).json()["results"]
    assert out[0]["quality_status"] == "SUSPECT_ARTEFACT" and out[0].get("classification") is None
    assert out[1]["quality_status"] == "VALID"
    assert client.get("/api/v1/alerts", headers=tokens["dr.patel"]).json() == []


def test_invalid_values(client, patel_patient):
    """TC-I13 | Invalid sensor values | Input: SpO2 104; future timestamp; non-numeric HR | Expected: INVALID; INVALID; 422 rejected"""
    f = Feeder(client, patel_patient)
    assert f.send(f.normal(spo2=104)).json()["results"][0]["quality_status"] == "INVALID"
    future = f.reading(f.normal(), measured_at=datetime.now(timezone.utc) + timedelta(hours=1))
    assert f.send(raw=[future]).json()["results"][0]["quality_status"] == "INVALID"
    bad = f.reading(f.normal())
    bad["heart_rate"] = "abc"
    assert f.send(raw=[bad]).status_code == 422


def test_delayed_readings(client, patel_patient, tokens):
    """TC-I14 | Delayed readings are accepted, ordered by device time and flagged | Input: 2 critical readings measured 10 min ago, sent out of order | Expected: LATE, still classified, alert marked delayed"""
    f = Feeder(client, patel_patient)
    t0 = datetime.now(timezone.utc) - timedelta(minutes=10)
    r1 = f.reading(f.normal(**CRITICAL_VITALS), measured_at=t0)
    r2 = f.reading(f.normal(**CRITICAL_VITALS), measured_at=t0 + timedelta(seconds=5))
    out = f.send(raw=[r2, r1]).json()["results"]
    assert [o["sequence_no"] for o in out] == [r1["sequence_no"], r2["sequence_no"]]
    assert all(o["quality_status"] == "LATE" and o["classification"] == "CRITICAL" for o in out)
    a = client.get("/api/v1/alerts", headers=tokens["dr.patel"]).json()[0]
    assert a["is_delayed_data"] and "DELAYED" in a["message"]


def test_duplicate_readings(client, patel_patient, db):
    """TC-I15 | Duplicate readings are idempotent | Input: same reading sent twice (retransmission) and twice within one batch | Expected: stored once, duplicates reported"""
    f = Feeder(client, patel_patient)
    r = f.reading(f.normal())
    assert f.send(raw=[r]).json()["stored"] == 1
    again = f.send(raw=[r, r]).json()
    assert again["stored"] == 0 and again["duplicates"] == 2
    assert db.scalar(select(func.count(SensorReading.id))) == 1


def test_device_auth(client, patel_patient, okafor_patient):
    """TC-I16 | Ingestion is protected by per-device credentials | Input: wrong key; valid key but other patient's MRN | Expected: 401; 403"""
    f = Feeder(client, patel_patient)
    assert f.send(f.normal(), headers={"X-Device-Serial": f.serial, "X-Device-Key": "wrong"}).status_code == 401
    bad = f.reading(f.normal())
    bad["patient_mrn"] = okafor_patient["mrn"]
    assert f.send(raw=[bad]).status_code == 403


def test_historical_retrieval(client, patel_patient, tokens):
    """TC-I17 | Historical readings retrieval with time filter | Input: 12 readings over 1 minute; query full and narrow range | Expected: chronological order with classifications; narrow range subset"""
    f = Feeder(client, patel_patient)
    f.send(*[f.normal(heart_rate=70 + i) for i in range(12)])
    rows = client.get(f"/api/v1/patients/{patel_patient['id']}/readings", headers=tokens["dr.patel"]).json()
    assert len(rows) == 12 and [r["heart_rate"] for r in rows] == [70 + i for i in range(12)]
    assert all(r["classification"] in ("NORMAL", "WARNING", "CRITICAL") for r in rows)
    mid = rows[5]["measured_at"]
    sub = client.get(f"/api/v1/patients/{patel_patient['id']}/readings", headers=tokens["dr.patel"], params={"from": mid}).json()
    assert len(sub) == 7


def test_patient_specific_thresholds(client, patel_patient, tokens):
    """TC-I18 | Patient-specific thresholds change classification | Input: SBP 186 with default thresholds, then with SBP warning_high 195 set by clinician | Expected: SBP threshold breach (WARNING) before; no threshold breach after; change audit-logged"""
    f = Feeder(client, patel_patient)
    latest_url = f"/api/v1/patients/{patel_patient['id']}/latest"
    before = f.send(f.normal(systolic_bp=186)).json()["results"][0]
    assert before["classification"] == "WARNING"
    assert client.get(latest_url, headers=tokens["dr.patel"]).json()["threshold_breaches"] == {"systolic_bp": "WARNING"}
    r = client.put(
        f"/api/v1/patients/{patel_patient['id']}/thresholds",
        headers=tokens["dr.patel"],
        json={"thresholds": [{"vital": "SBP", "critical_low": 90, "warning_low": 100, "warning_high": 195, "critical_high": 225, "reason": "Long-standing hypertension"}]},
    )
    assert r.status_code == 200 and next(t for t in r.json() if t["vital"] == "SBP")["set_by"] == "dr.patel"
    f.send(f.normal(systolic_bp=186))
    assert client.get(latest_url, headers=tokens["dr.patel"]).json()["threshold_breaches"] is None
    logs = client.get("/api/v1/audit-logs", headers=tokens["admin"], params={"action": "THRESHOLDS_UPDATED"}).json()
    assert logs and logs[0]["username"] == "dr.patel"


def test_threshold_validation(client, patel_patient, okafor_patient, tokens):
    """TC-I19 | Threshold validation and protection | Input: warning_high < warning_low; glucose for non-diabetic; Patel editing Okafor's patient | Expected: 422; 422; 403"""
    url = f"/api/v1/patients/{patel_patient['id']}/thresholds"
    assert client.put(url, headers=tokens["dr.patel"], json={"thresholds": [{"vital": "HR", "warning_low": 100, "warning_high": 60}]}).status_code == 422
    non_diab = next(p for p in patients_of(client, tokens["dr.okafor"]) if not ({"T1DM", "T2DM"} & set(p["condition_codes"])))
    assert client.put(f"/api/v1/patients/{non_diab['id']}/thresholds", headers=tokens["dr.okafor"], json={"thresholds": [{"vital": "GLUCOSE", "warning_low": 70}]}).status_code == 422
    assert client.put(f"/api/v1/patients/{okafor_patient['id']}/thresholds", headers=tokens["dr.patel"], json={"thresholds": [{"vital": "HR", "warning_high": 120}]}).status_code == 403


def test_alert_lifecycle_and_cooldown(client, patel_patient, tokens):
    """TC-I20 | Alert acknowledge/resolve lifecycle and warning cooldown | Input: create warning; ack; ack again; resolve; new warnings | Expected: ACKNOWLEDGED; 409; RESOLVED; new warnings SUPPRESSED by cooldown"""
    f = Feeder(client, patel_patient)
    f.send(*[f.normal(**WARNING_VITALS)] * 2)
    a = client.get("/api/v1/alerts", headers=tokens["dr.patel"]).json()[0]
    r = client.post(f"/api/v1/alerts/{a['id']}/acknowledge", headers=tokens["dr.patel"], json={"note": "Phoned patient"})
    assert r.json()["status"] == "ACKNOWLEDGED" and r.json()["acknowledged_by_name"] == "dr.patel"
    assert client.post(f"/api/v1/alerts/{a['id']}/acknowledge", headers=tokens["dr.patel"], json={}).status_code == 409
    r = client.post(f"/api/v1/alerts/{a['id']}/resolve", headers=tokens["dr.patel"], json={"note": "Medication adjusted"})
    assert r.json()["status"] == "RESOLVED" and r.json()["resolution_note"] == "Medication adjusted"
    out = f.send(*[f.normal(**WARNING_VITALS)] * 3).json()["results"]
    assert "SUPPRESSED" in [o["alert_action"] for o in out]
    assert len([x for x in client.get("/api/v1/alerts", headers=tokens["dr.patel"]).json() if x["status"] != "RESOLVED"]) == 0


def test_dashboard_reflects_new_readings(client, patel_patient, tokens):
    """TC-I21 | Dashboard data updates when new readings arrive | Input: summary before/after a critical burst | Expected: readings_last_hour increases; critical alert counted; patient latest = CRITICAL"""
    before = client.get("/api/v1/dashboard/summary", headers=tokens["dr.patel"]).json()
    f = Feeder(client, patel_patient)
    f.send_now(f.normal(**CRITICAL_VITALS))
    f.send_now(f.normal(**CRITICAL_VITALS))
    after = client.get("/api/v1/dashboard/summary", headers=tokens["dr.patel"]).json()
    assert after["readings_last_hour"] == before["readings_last_hour"] + 2
    assert after["active_critical_alerts"] == before["active_critical_alerts"] + 1
    assert after["recent_activity"][0]["event"] == "CREATED"
    p = next(x for x in patients_of(client, tokens["dr.patel"]) if x["id"] == patel_patient["id"])
    assert p["latest"]["classification"] == "CRITICAL"


def test_monitoring_config_and_device_config(client, patel_patient, tokens):
    """TC-I22 | Configurable sensor interval reaches the device | Input: clinician sets interval 2 s; device GET /ingest/config | Expected: 200 and interval_seconds = 2"""
    r = client.put(f"/api/v1/patients/{patel_patient['id']}/monitoring-config", headers=tokens["dr.patel"], json={"interval_seconds": 2})
    assert r.status_code == 200 and r.json()["interval_seconds"] == 2
    f = Feeder(client, patel_patient)
    assert client.get("/api/v1/ingest/config", headers=f.headers).json()["interval_seconds"] == 2


def test_patient_without_baseline(client, tokens, db):
    """TC-I23 | Patient registered without baseline vitals | Input: admin creates HTN patient with no baseline; 30 normal readings, then warning readings | Expected: every batch 200, explanation baselines finite (JSON-safe), baseline auto-enrolled from the first 30 VALID readings and audit-logged"""
    import math
    import uuid

    from app.models import Patient

    clin = client.get("/api/v1/clinicians", headers=tokens["admin"]).json()[0]
    p = client.post(
        "/api/v1/patients",
        headers=tokens["admin"],
        json={"synthetic_name": "No Baseline", "age": 64, "sex": "M", "condition_codes": ["HTN"], "assigned_clinician_id": clin["id"]},
    ).json()
    assert all(v is None for v in p["baseline"].values())
    f = Feeder(client, p)
    f.baseline = {"heart_rate": 74, "spo2": 97, "systolic_bp": 138, "diastolic_bp": 86, "temperature_c": 36.7, "glucose_mg_dl": None}
    t0 = datetime.now(timezone.utc) - timedelta(seconds=80)
    stamps = iter(t0 + timedelta(seconds=2 * i) for i in range(40))  # on time: within the lateness tolerance
    for _ in range(3):
        r = f.send(raw=[f.reading(f.normal(), measured_at=next(stamps)) for _ in range(10)])
        assert r.status_code == 200, r.text
        assert all(o["quality_status"] == "VALID" for o in r.json()["results"])
    detail = client.get(f"/api/v1/patients/{p['id']}", headers=tokens["admin"]).json()
    enrolled = detail["baseline"]
    assert all(enrolled[v] is not None for v in ("heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature_c"))
    assert enrolled["glucose_mg_dl"] is None and abs(enrolled["heart_rate"] - 74) <= 1
    assert client.get("/api/v1/audit-logs", headers=tokens["admin"], params={"action": "BASELINE_ENROLLED"}).json()
    r = f.send(raw=[f.reading(f.normal(heart_rate=118, systolic_bp=190, diastolic_bp=112), measured_at=next(stamps)) for _ in range(3)])
    assert r.status_code == 200, r.text
    assert any(o["classification"] in ("WARNING", "CRITICAL") for o in r.json()["results"])
    pid = uuid.UUID(p["id"])
    preds = list(db.scalars(select(Prediction).where(Prediction.patient_id == pid)))
    assert preds
    for pred in preds:
        for e in pred.explanation or []:
            assert e["baseline"] is not None and math.isfinite(e["baseline"]) and math.isfinite(e["value"])
    assert db.get(Patient, pid).baseline_heart_rate is not None


def test_effective_baseline_never_nan():
    """TC-I24 | Missing baseline falls back to the window median, never NaN | Input: patient with no baseline, 11-reading window | Expected: finite baseline per monitored vital"""
    import math

    import pandas as pd

    from app.models import Patient
    from app.services.ingestion import effective_baseline

    p = Patient(mrn="X", synthetic_name="X", age=50, baseline_heart_rate=None, baseline_spo2=96.0)
    frame = pd.DataFrame({"heart_rate": [70.0 + i for i in range(11)], "spo2": [96.0] * 11, "systolic_bp": [120.0] * 11, "diastolic_bp": [80.0] * 11, "temperature_c": [36.7] * 11, "glucose_mg_dl": [float("nan")] * 11})
    b = effective_baseline(p, frame)
    assert b["heart_rate"] == 75.0 and b["spo2"] == 96.0
    assert all(math.isfinite(b[v]) for v in ("heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature_c"))
