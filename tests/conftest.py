"""Shared pytest fixtures.

Tests run against PostgreSQL when TEST_DATABASE_URL is reachable (default: the local
'smartvitals_test' database), otherwise against a temporary SQLite file. Every test that uses the
``client`` fixture gets a freshly created and seeded database.
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "simulator"))


def _pick_db_url() -> str:
    url = os.getenv("TEST_DATABASE_URL", "postgresql+psycopg://smartvitals:smartvitals@localhost:5432/smartvitals_test")
    if url.startswith("postgresql"):
        try:
            import psycopg

            psycopg.connect(url.replace("postgresql+psycopg", "postgresql"), connect_timeout=3).close()
            return url
        except Exception:  # noqa: BLE001
            pass
    return "sqlite:///" + os.path.join(tempfile.mkdtemp(), "smartvitals_test.db")


DB_URL = _pick_db_url()
os.environ.update(
    DATABASE_URL=DB_URL,
    MONITOR_ENABLED="false",
    SEED_ON_STARTUP="true",
    JWT_SECRET="test-secret-0123456789-abcdefghijklmnop",
    DEVICE_KEY_SECRET="test-device-secret",
    # Pin the settings the tests rely on, so a local .env (e.g. created by start.sh) cannot change them.
    LATE_TOLERANCE_SECONDS="120",
    CONSECUTIVE_FAULTS_FOR_TECHNICAL_ALERT="5",
    SEED_PATIENTS="12",
    DEMO_ADMIN_PASSWORD="Admin#2026",
    DEMO_CLINICIAN_PASSWORD="Clinician#2026",
    DEMO_PATIENT_PASSWORD="Patient#2026",
)

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from fastapi.testclient import TestClient  # noqa: E402

import app.models  # noqa: E402,F401
from app.core.security import device_key_for  # noqa: E402
from app.db.session import Base, get_engine, init_engine, session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.ml_runtime.model_service import model_service  # noqa: E402

init_engine(DB_URL)
PASSWORDS = {"admin": "Admin#2026", "dr.patel": "Clinician#2026", "dr.okafor": "Clinician#2026", "dr.chen": "Clinician#2026", "patient.sv0001": "Patient#2026"}


def pytest_report_header(config):
    return f"Smart Vitals test database: {DB_URL.split('@')[-1] if '@' in DB_URL else DB_URL}"


@pytest.fixture
def client():
    Base.metadata.drop_all(get_engine())
    with TestClient(app) as c:  # lifespan creates tables, seeds data and loads the model
        yield c
    s = get_settings()
    model_service.load(s.model_path, s.isolation_forest_path, s.model_metadata_path)


@pytest.fixture
def db():
    s = session_factory()()
    yield s
    s.close()


def login(client, username: str, password: str | None = None) -> dict:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password or PASSWORDS[username]})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def tokens(client):
    return {u: login(client, u) for u in PASSWORDS}


def patients_of(client, headers) -> list[dict]:
    r = client.get("/api/v1/patients", headers=headers)
    assert r.status_code == 200
    return r.json()


class Feeder:
    """Builds and sends readings for one patient through the device API."""

    def __init__(self, client, patient: dict):
        self.client = client
        self.p = patient
        self.serial = f"DEV-{patient['mrn'].split('-')[1]}"
        self.headers = {"X-Device-Serial": self.serial, "X-Device-Key": device_key_for(self.serial)}
        self.seq = 1000
        self.t = datetime.now(timezone.utc) - timedelta(seconds=90)  # recent: within the lateness tolerance
        detail = client.get(f"/api/v1/patients/{patient['id']}", headers=login(client, "admin")).json()
        self.baseline = {k: (round(v) if k != "temperature_c" else round(v, 1)) if v is not None else None for k, v in detail["baseline"].items()}
        self.glucose = detail["glucose_enabled"]

    def normal(self, **override) -> dict:
        """Baseline vitals with small realistic jitter (identical values would be a flatline = frozen sensor)."""
        self._j = getattr(self, "_j", 0) + 1
        j = (-1, 0, 1, 0)[self._j % 4]
        v = {
            "heart_rate": self.baseline["heart_rate"] + j,
            "spo2": min(100, self.baseline["spo2"] + (self._j % 2)),
            "systolic_bp": self.baseline["systolic_bp"] + 2 * j,
            "diastolic_bp": self.baseline["diastolic_bp"] + j,
            "temperature_c": round(self.baseline["temperature_c"] + 0.1 * j, 1),
        }
        if self.glucose:
            v["glucose_mg_dl"] = self.baseline["glucose_mg_dl"] + 2 * j
        v.update(override)
        return v

    def reading(self, values: dict, measured_at: datetime | None = None, seq: int | None = None) -> dict:
        self.seq += 1
        self.t += timedelta(seconds=5)
        return {
            "device_serial": self.serial,
            "patient_mrn": self.p["mrn"],
            "sequence_no": seq if seq is not None else self.seq,
            "measured_at": (measured_at or self.t).isoformat(),
            "battery_pct": 80,
            **values,
        }

    def send(self, *values_list: dict, headers: dict | None = None, raw: list | None = None):
        body = {"readings": raw if raw is not None else [self.reading(v) for v in values_list]}
        return self.client.post("/api/v1/ingest/readings", json=body, headers=headers or self.headers)

    def send_now(self, values: dict):
        """Send one reading timestamped 'now' (not late)."""
        r = self.reading(values, measured_at=datetime.now(timezone.utc))
        return self.client.post("/api/v1/ingest/readings", json={"readings": [r]}, headers=self.headers)


@pytest.fixture
def patel_patient(client, tokens):
    """A seeded patient assigned to dr.patel (SV-0001: hypertension + type 1 diabetes)."""
    return next(p for p in patients_of(client, tokens["dr.patel"]) if p["mrn"] == "SV-0001")


@pytest.fixture
def okafor_patient(client, tokens):
    return patients_of(client, tokens["dr.okafor"])[0]


CRITICAL_VITALS = {"heart_rate": 138, "spo2": 88, "systolic_bp": 86, "diastolic_bp": 50, "temperature_c": 39.6}
WARNING_VITALS = {"systolic_bp": 186, "diastolic_bp": 104}
