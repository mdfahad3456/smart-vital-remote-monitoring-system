"""Patient-specific alert thresholds (brief rule 10)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Patient, PatientThreshold
from smartvitals_core.vitals import CODE_TO_VITAL, DEFAULT_THRESHOLDS, VITAL_CODES, Threshold


def default_rows_for(glucose_enabled: bool) -> list[dict]:
    rows = []
    for vital, thr in DEFAULT_THRESHOLDS.items():
        if vital == "glucose_mg_dl" and not glucose_enabled:
            continue
        rows.append(
            {
                "vital": VITAL_CODES[vital],
                "warning_low": thr.warning_low,
                "warning_high": thr.warning_high,
                "critical_low": thr.critical_low,
                "critical_high": thr.critical_high,
            }
        )
    return rows


def thresholds_for(patient: Patient) -> dict[str, Threshold]:
    """Effective thresholds: patient-specific rows, falling back to defaults per vital."""
    glucose = bool(patient.monitoring_config and patient.monitoring_config.glucose_enabled)
    out = {v: t for v, t in DEFAULT_THRESHOLDS.items() if glucose or v != "glucose_mg_dl"}
    for row in patient.thresholds:
        vital = CODE_TO_VITAL[row.vital]
        if vital == "glucose_mg_dl" and not glucose:
            continue
        out[vital] = Threshold(row.warning_low, row.warning_high, row.critical_low, row.critical_high)
    return out


def validate_threshold(item) -> None:
    thr = Threshold(item.warning_low, item.warning_high, item.critical_low, item.critical_high)
    if not thr.is_ordered():
        raise ValueError(f"{item.vital}: thresholds must satisfy critical_low <= warning_low <= warning_high <= critical_high")
    if all(x is None for x in (item.warning_low, item.warning_high, item.critical_low, item.critical_high)):
        raise ValueError(f"{item.vital}: at least one bound is required")


def upsert(db: Session, patient: Patient, items, user_id) -> list[PatientThreshold]:
    existing = {t.vital: t for t in patient.thresholds}
    changed = []
    for item in items:
        validate_threshold(item)
        row = existing.get(item.vital)
        if row is None:
            row = PatientThreshold(patient_id=patient.id, vital=item.vital)
            patient.thresholds.append(row)
        row.warning_low, row.warning_high = item.warning_low, item.warning_high
        row.critical_low, row.critical_high = item.critical_low, item.critical_high
        row.reason = item.reason
        row.set_by_user_id = user_id
        changed.append(row)
    db.flush()
    return changed
