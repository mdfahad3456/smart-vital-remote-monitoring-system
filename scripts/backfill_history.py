"""Backfill SYNTHETIC monitoring history so the dashboard has trends and past alerts to show.

    python scripts/backfill_history.py --hours 4

For each seeded patient, generates one reading per simulated minute for the last N hours with the
shared generator (random episodes and faults), and passes every reading through the REAL ingestion
pipeline (quality -> ML -> thresholds -> alert policy), as if it had arrived on time. Clinical
alerts raised in this history are then resolved by the administrator with a note, to simulate the
clinical review that would already have happened. Idempotent per minute (sequence numbers are time based).
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.session import session_factory  # noqa: E402
from app.main import init_database  # noqa: E402
from app.ml_runtime.model_service import model_service  # noqa: E402
from app.models import Alert, Device, Patient, User  # noqa: E402
from app.schemas import ReadingIn  # noqa: E402
from app.services import alerts as alert_svc  # noqa: E402
from app.services.ingestion import process_batch  # noqa: E402
from smartvitals_core.generator import PatientStream, StreamConfig, make_cohort  # noqa: E402

DEMO_SEED = 2026


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=4.0)
    args = ap.parse_args()
    s = get_settings()
    init_database()
    model_service.load(s.model_path, s.isolation_forest_path, s.model_metadata_path)
    if not model_service.available:
        print("WARNING: model not loaded, history will use rule fallback")
    steps = int(args.hours * 60)
    end = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=2)
    profiles = {p.patient_key: p for p in make_cohort(s.seed_patients, DEMO_SEED)}
    db = session_factory()()
    admin = db.scalars(select(User).where(User.role == "ADMIN")).first()
    total = 0
    for i, patient in enumerate(db.scalars(select(Patient).order_by(Patient.mrn)).all()):
        prof = profiles.get(patient.mrn)
        if prof is None:
            continue
        device = db.scalars(select(Device).where(Device.patient_id == patient.id)).first()
        stream = PatientStream(prof, np.random.default_rng(DEMO_SEED * 7 + i), StreamConfig(episode_rate_per_day=6.0, fault_scale=1.0))
        for k in range(steps):
            g = stream.step()
            t = end - timedelta(minutes=steps - 1 - k)
            r = ReadingIn(
                device_serial=device.serial,
                patient_mrn=patient.mrn,
                sequence_no=int(t.timestamp() * 1000),
                measured_at=t,
                battery_pct=90.0,
                gateway_flags=["historical_backfill"],
                **{v: g[v] for v in ("heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature_c", "glucose_mg_dl")},
            )
            process_batch(db, device, [r], received_at=t + timedelta(seconds=2))
            total += 1
        # Simulated clinical follow-up: every historical alert has been reviewed and resolved.
        for a in db.scalars(select(Alert).where(Alert.patient_id == patient.id, Alert.status != "RESOLVED")):
            alert_svc.resolve(db, a, admin, "Reviewed and resolved during synthetic history backfill (simulated clinical follow-up).")
        db.commit()
        print(f"{patient.mrn}: {steps} readings")
    # Devices go quiet after backfill until the simulator starts; mark them NEW so no false 'disconnected' alerts.
    for d in db.scalars(select(Device)):
        d.status = "NEW"
    db.commit()
    print(f"Backfilled {total} synthetic readings ending {end.isoformat()}")


if __name__ == "__main__":
    main()
