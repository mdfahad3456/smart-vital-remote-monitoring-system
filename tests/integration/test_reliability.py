"""Reliability tests: database failures, model failures, disconnections, network outages (edge buffer)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from conftest import CRITICAL_VITALS, Feeder, login
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.db.session import session_factory
from app.ml_runtime.model_service import model_service
from app.models import Device, SensorReading
from app.services.monitor import check_connections


def test_database_failure_returns_503_and_no_partial_write(client, patel_patient, db, monkeypatch):
    """TC-R01 | Database failure during ingestion | Input: commit raises OperationalError | Expected: 503, nothing stored; retry after recovery stores the reading"""
    f = Feeder(client, patel_patient)
    r = f.reading(f.normal())
    from sqlalchemy.orm import Session

    original = Session.commit

    def broken(self):
        raise OperationalError("COMMIT", {}, Exception("simulated database outage"))

    monkeypatch.setattr(Session, "commit", broken)
    resp = f.send(raw=[r])
    assert resp.status_code == 503 and "Database" in resp.json()["detail"]
    monkeypatch.setattr(Session, "commit", original)
    assert db.scalar(select(func.count(SensorReading.id))) == 0
    retry = f.send(raw=[r])
    assert retry.status_code == 200 and retry.json()["stored"] == 1


def test_health_reports_database_down(client, monkeypatch):
    """TC-R02 | Health check detects database unavailability | Input: engine connect raises | Expected: status degraded, database false"""
    import app.main as main

    class Broken:
        def connect(self):
            raise OperationalError("SELECT 1", {}, Exception("down"))

    monkeypatch.setattr(main, "get_engine", lambda: Broken())
    h = client.get("/api/v1/health").json()
    assert h["status"] == "degraded" and h["database"] is False


def test_model_failure_falls_back_to_rules(client, patel_patient, tokens):
    """TC-R03 | Model prediction error handled safely | Input: model unloaded, then 3 critical readings (first is held as a suspected artefact after the sudden jump) | Expected: readings stored, rule fallback used, alert still raised; health shows fallback_mode"""
    model_service.unload()
    assert client.get("/api/v1/health").json()["fallback_mode"] is True
    f = Feeder(client, patel_patient)
    normal = f.send(f.normal()).json()["results"][0]
    assert normal["classification"] == "NORMAL" and normal["source"] == "FALLBACK_RULES"
    out = f.send(*[f.normal(**CRITICAL_VITALS)] * 3).json()["results"]
    assert out[0]["quality_status"] == "SUSPECT_ARTEFACT"
    assert out[2]["classification"] == "CRITICAL" and out[2]["alert_action"] == "CREATE"


def test_model_exception_falls_back(client, patel_patient, monkeypatch):
    """TC-R04 | Unexpected exception inside the model | Input: predict() raises RuntimeError | Expected: reading still classified by rule fallback, no 500"""
    monkeypatch.setattr(model_service, "predict", lambda *_: (_ for _ in ()).throw(RuntimeError("boom")))
    f = Feeder(client, patel_patient)
    r = f.send(f.normal())
    assert r.status_code == 200 and r.json()["results"][0]["source"] == "FALLBACK_RULES"


def test_sensor_disconnection_detected(client, patel_patient, tokens, db):
    """TC-R05 | Sensor disconnection | Input: device last seen 10 min ago, heartbeat timeout 30 s; then heartbeat resumes | Expected: device OFFLINE, TECHNICAL 'DISCONNECTED' alert (not clinical); auto-resolved on heartbeat"""
    f = Feeder(client, patel_patient)
    f.send_now(f.normal())
    dev = db.scalars(select(Device).where(Device.serial == f.serial)).one()
    dev.last_seen_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    db.commit()
    s2 = session_factory()()
    assert check_connections(s2) == [f.serial]
    s2.close()
    alerts = client.get("/api/v1/alerts", headers=tokens["dr.patel"], params={"status": "ACTIVE"}).json()
    assert [(a["alert_type"], a["reason_code"]) for a in alerts] == [("TECHNICAL", "DISCONNECTED")]
    assert client.post("/api/v1/ingest/heartbeat", headers=f.headers, json={"device_serial": f.serial, "battery_pct": 50}).status_code == 204
    assert client.get("/api/v1/alerts", headers=tokens["dr.patel"], params={"status": "ACTIVE"}).json() == []


@pytest.fixture
def gateway(client, patel_patient, tmp_path):
    from gateway.edge_gateway import BufferStore, EdgeGateway

    f = Feeder(client, patel_patient)
    gw = EdgeGateway("http://testserver", f.serial, f.headers["X-Device-Key"], patel_patient["condition_codes"], True, BufferStore(str(tmp_path / "buf.sqlite3")))
    gw.session = client  # route the gateway's HTTP calls into the test app
    return gw, f


def test_network_interruption_store_and_forward(gateway, db):
    """TC-R06 | Network interruption at the edge | Input: uplink down while 20 readings are produced (measured 5 min ago), then restored | Expected: 0 sent during outage, 20 buffered; after recovery all 20 stored, none lost, marked LATE"""
    gw, f = gateway
    gw.network_down_until = 9e18
    t0 = datetime.now(timezone.utc) - timedelta(minutes=5)
    for i in range(20):
        gw.accept(f.reading(f.normal(heart_rate=70 + (i % 3)), measured_at=t0 + timedelta(seconds=5 * i)))
    assert gw.flush() == 0 and gw.store.size(gw.serial) == 20
    gw.network_down_until = 0
    assert gw.flush() == 20 and gw.store.size(gw.serial) == 0
    statuses = db.scalars(select(SensorReading.quality_status)).all()
    assert len(statuses) == 20 and set(statuses) == {"LATE"}


def test_edge_priority_and_local_alert(gateway):
    """TC-R07 | Edge hard-limit check works offline | Input: uplink down; normal reading, then SpO2 80 twice (first = suspected probe artefact, second confirms) | Expected: confirmed reading flagged PRIORITY_HARD_LIMIT, one local alert, queued ahead of older readings"""
    gw, f = gateway
    gw.network_down_until = 9e18
    gw.accept(f.reading(f.normal()))
    first = gw.accept(f.reading(f.normal(spo2=80)))
    assert "edge_quality:SUSPECT_ARTEFACT" in first["gateway_flags"] and gw.stats.local_alerts == 0
    gw.accept(f.reading(f.normal(spo2=80)))
    assert gw.stats.local_alerts == 1
    head = gw.store.take(gw.serial, 1)[0]
    assert head["spo2"] == 80 and "PRIORITY_HARD_LIMIT" in head["gateway_flags"]


def test_gateway_retransmission_is_idempotent(gateway, db):
    """TC-R08 | Retransmitted readings after a lost acknowledgement | Input: 5 readings acknowledged, then re-sent by the gateway | Expected: response reports 5 duplicates, DB still holds 5"""
    gw, f = gateway
    for _ in range(5):
        gw.accept(f.reading(f.normal()))
    gw.flush()
    res = gw.retransmit_last()
    assert res["duplicates"] == 5 and res["stored"] == 0
    assert db.scalar(select(func.count(SensorReading.id))) == 5


def test_server_error_keeps_buffer(gateway, monkeypatch):
    """TC-R09 | Cloud returns 5xx | Input: ingestion endpoint returns 503 | Expected: gateway keeps readings buffered for retry"""
    gw, f = gateway

    class Resp:
        status_code = 503
        text = "unavailable"

    monkeypatch.setattr(gw.session, "post", lambda *a, **k: Resp())
    gw.accept(f.reading(f.normal()))
    assert gw.flush() == 0 and gw.store.size(gw.serial) == 1 and gw.stats.send_failures == 1


def test_rejected_reading_does_not_block_queue(gateway, db):
    """TC-R10 | One malformed reading cannot block the edge queue | Input: 5 buffered readings, one with a non-numeric value and one for another patient | Expected: batch re-sent one by one; 3 good readings stored, 2 moved to the dead-letter table, buffer empty"""
    gw, f = gateway
    readings = [f.reading(f.normal()) for _ in range(5)]
    readings[1]["heart_rate"] = "abc"  # 422 at the API boundary
    readings[3]["patient_mrn"] = "SV-0099"  # 403: not this device's patient
    for r in readings:
        gw.store.put(gw.serial, r["sequence_no"], r, False)
    assert gw.flush() == 3
    assert gw.store.size(gw.serial) == 0 and gw.stats.rejected == 2
    assert [(x["sequence_no"], x["status"]) for x in gw.store.rejected(gw.serial)] == [(readings[1]["sequence_no"], 422), (readings[3]["sequence_no"], 403)]
    assert db.scalar(select(func.count(SensorReading.id))) == 3
