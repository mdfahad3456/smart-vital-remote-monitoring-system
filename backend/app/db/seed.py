"""Seed SYNTHETIC demonstration data: administrator, clinicians, patients, devices and thresholds.

Patients come from the same synthetic generator used to train the model (a different seed, so
none of them were in the training data). Names are invented. Passwords are demo values from the
environment and must be changed for any shared deployment.
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models import Clinician, User
from app.services.patients import create_patient, ensure_conditions
from smartvitals_core.generator import make_cohort

log = logging.getLogger("smartvitals.seed")
DEMO_SEED = 2026  # cohort seed for the live demo (training used seed 42)

CLINICIANS = [
    ("dr.patel", "Dr Anika Patel", "Cardiology", "4101"),
    ("dr.okafor", "Dr Chidi Okafor", "Diabetes & Endocrinology", "4102"),
    ("dr.chen", "Dr Mei Chen", "General Practice", "4103"),
]

HISTORY_NOTES = {
    "LOW": "Synthetic history: stable on current treatment; no recent admissions.",
    "MEDIUM": "Synthetic history: condition partially controlled; medication reviewed in last 6 months.",
    "HIGH": "Synthetic history: multiple chronic conditions and/or recent admissions; close monitoring advised.",
}


def seed(db: Session) -> bool:
    """Idempotent: does nothing if users already exist. Returns True if data was created."""
    if db.scalar(select(User.id).limit(1)):
        return False
    s = get_settings()
    ensure_conditions(db)
    admin = User(username="admin", email="admin@smartvitals.example", password_hash=hash_password(s.demo_admin_password), role="ADMIN")
    db.add(admin)
    clinicians = []
    for username, name, specialty, ext in CLINICIANS:
        u = User(username=username, email=f"{username}@smartvitals.example", password_hash=hash_password(s.demo_clinician_password), role="CLINICIAN")
        db.add(u)
        db.flush()
        c = Clinician(user_id=u.id, full_name=name, specialty=specialty, contact_extension=ext)
        db.add(c)
        clinicians.append(c)
    db.flush()

    profiles = make_cohort(s.seed_patients, DEMO_SEED)
    first_patient = None
    for i, p in enumerate(profiles):
        patient, _device, _key = create_patient(
            db,
            synthetic_name=p.synthetic_name,
            age=p.age,
            sex=p.sex,
            condition_codes=p.conditions,
            prior_admissions_12m=p.prior_admissions_12m,
            clinician_id=clinicians[i % len(clinicians)].id,
            baseline={k: (None if v != v else v) for k, v in p.recorded_baseline.items()},
            history_notes=None,
            interval_seconds=5,
            mrn=p.patient_key,
        )
        patient.history_notes = HISTORY_NOTES[patient.risk_category] + f" Prior admissions (12 months): {p.prior_admissions_12m}."
        first_patient = first_patient or patient
    # Optional patient-portal account for the first synthetic patient (brief rule 5).
    db.add(
        User(
            username=f"patient.{first_patient.mrn.lower().replace('-', '')}",
            email=None,
            password_hash=hash_password(s.demo_patient_password),
            role="PATIENT",
            patient_id=first_patient.id,
        )
    )
    db.commit()
    log.info("Seeded synthetic demo data: %d patients, %d clinicians", len(profiles), len(clinicians))
    return True
