"""Ingestion pipeline for one batch of readings from an edge gateway.

For each reading, in device-timestamp order:

1. Idempotency: a (device, sequence_no) pair already stored is a DUPLICATE and is skipped.
2. Data quality (smartvitals_core.quality) using the patient's stored history.
3. Classification, only for VALID/LATE readings:
   a. features from the last valid readings (smartvitals_core.features) -> ML model;
      on model failure -> adapted-NEWS2 rule fallback (is_fallback = True);
   b. patient-specific thresholds -> threshold class;
   c. absolute hard safety limits;
   final class = max(ML class, threshold class), CRITICAL if a hard limit is breached.
   MISSING readings are not classified by the model; only the vitals that ARE present are
   checked against hard limits, so missing data itself can never produce a CRITICAL alert.
4. Alert policy (persistence, de-duplication, escalation, cooldown).
5. Sensor-health tracking: consecutive unusable readings raise a TECHNICAL alert, which is
   resolved automatically once valid data returns.

The whole batch is one database transaction. If the database fails, nothing is half-written and
the API returns 503 so the gateway keeps the readings in its buffer and retries.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import utcnow
from app.ml_runtime.model_service import ModelUnavailable, model_service
from app.models import Device, ModelVersion, Patient, Prediction, SensorReading
from app.services import alerts as alert_svc
from app.services import audit
from app.services.thresholds import thresholds_for
from smartvitals_core import rules
from smartvitals_core.features import HISTORY_WINDOW, compute_features
from smartvitals_core.quality import CLASSIFIABLE, MISSING, assess_reading, required_vitals, step_overrides_for
from smartvitals_core.risk import context_features
from smartvitals_core.vitals import CLASSES, VITALS, hard_limit_breaches, threshold_breaches

log = logging.getLogger("smartvitals.ingest")
UNUSABLE = ("MISSING", "INVALID", "SUSPECT_ARTEFACT")
ENROLMENT_READINGS = 30  # VALID readings used to enrol a missing baseline


class IngestAuthError(PermissionError):
    pass


def _active_model_version_id(db: Session) -> int | None:
    if not model_service.available:
        return None
    mv = db.scalars(select(ModelVersion).where(ModelVersion.version == model_service.version)).first()
    if mv is None:
        b = model_service.bundle
        mv = ModelVersion(
            version=b["version"],
            algorithm=b["algorithm"],
            artefact_path=str(model_service.path),
            feature_list=b["feature_names"],
            metrics=(model_service.metadata or {}).get("test_metrics"),
            trained_at=datetime.fromisoformat(b["trained_at"]) if b.get("trained_at") else None,
        )
        db.add(mv)
        db.flush()
    return mv.id


def effective_baseline(patient: Patient, frame: pd.DataFrame) -> dict[str, float]:
    """Patient baseline with every value finite.

    A vital with no recorded baseline (e.g. a patient registered without enrolment vitals) falls
    back to the median of the current feature window, which is exactly what compute_features
    would do internally. Making it explicit keeps NaN out of the explanation stored as JSON
    (PostgreSQL rejects NaN in JSON columns) and out of the occlusion explanation itself.
    """
    out: dict[str, float] = {}
    for k, v in patient.baseline().items():
        if v is not None and math.isfinite(v):
            out[k] = float(v)
            continue
        col = frame[k].to_numpy(dtype=float) if k in frame else np.array([])
        med = float(np.nanmedian(col)) if col.size and np.isfinite(col).any() else float("nan")
        out[k] = med if math.isfinite(med) else float("nan")
    return out


def maybe_enrol_baseline(db: Session, patient: Patient) -> list[str]:
    """Auto-enrolment: if a monitored vital has no baseline yet, set it from the median of the
    patient's first ``ENROLMENT_READINGS`` VALID readings. Returns the vitals enrolled.

    Without this, a patient registered without baseline vitals would be compared only with a
    rolling ~11-reading median, so gradual deterioration would barely move the delta features.
    """
    req = required_vitals(bool(patient.monitoring_config and patient.monitoring_config.glucose_enabled))
    missing = [v for v in req if getattr(patient, f"baseline_{v}") is None]
    if not missing:
        return []
    rows = list(
        db.scalars(
            select(SensorReading)
            .where(SensorReading.patient_id == patient.id, SensorReading.quality_status == "VALID")
            .order_by(SensorReading.measured_at)
            .limit(ENROLMENT_READINGS)
        )
    )
    if len(rows) < ENROLMENT_READINGS:
        return []
    enrolled = []
    for v in missing:
        vals = [getattr(r, v) for r in rows if getattr(r, v) is not None]
        if vals:
            setattr(patient, f"baseline_{v}", round(float(np.median(vals)), 1))
            enrolled.append(v)
    if enrolled:
        audit.record(db, "BASELINE_ENROLLED", None, "patient", patient.id, username="system", details={"vitals": enrolled, "readings": len(rows)})
        log.info("Baseline enrolled for %s from %d valid readings: %s", patient.mrn, len(rows), enrolled)
    return enrolled


def _row_to_hist(r: SensorReading) -> dict:
    return {**r.values(), "quality_status": r.quality_status, "quality_detail": r.quality_detail or {}}


def classify(db: Session, patient: Patient, reading: SensorReading, history: list[SensorReading]) -> tuple[Prediction | None, bool]:
    """Return (prediction, hard_limit_breached). Prediction is None if the reading is not classifiable."""
    cfg = patient.monitoring_config
    values = reading.values()
    if not cfg.glucose_enabled:
        values["glucose_mg_dl"] = None
    hard = hard_limit_breaches(values)

    if reading.quality_status == MISSING:
        if not hard:
            return None, False
        return (
            Prediction(
                reading_id=reading.id,
                patient_id=patient.id,
                predicted_class="CRITICAL",
                source="HARD_LIMIT",
                hard_limit_breaches=hard,
            ),
            True,
        )
    if reading.quality_status not in CLASSIFIABLE:
        return None, False

    thr_cls, breached = threshold_breaches(values, thresholds_for(patient))
    ml_cls, probs, explanation, anomaly, anomaly_flag, fallback = None, None, None, None, None, False
    try:
        valid_hist = [h for h in history if h.quality_status in CLASSIFIABLE][-HISTORY_WINDOW:]
        frame = pd.DataFrame([h.values() for h in valid_hist] + [reading.values()], columns=list(VITALS)).astype(float)
        baseline = effective_baseline(patient, frame)
        ctx = context_features(patient.condition_codes, patient.age, patient.risk_score)
        ctx["glucose_monitored"] = float(cfg.glucose_enabled)
        feats = compute_features(frame, baseline, ctx).iloc[[-1]].reset_index(drop=True)
        ml_cls, probs = model_service.predict(feats)
        explanation = model_service.explain(feats, ml_cls, baseline, cfg.glucose_enabled) if max(ml_cls, thr_cls) > 0 else []
        anomaly, anomaly_flag = model_service.anomaly(feats)
    except (ModelUnavailable, ValueError, KeyError, FloatingPointError) as exc:
        log.warning("ML prediction failed for reading %s (%s); using rule fallback", reading.id, exc)
        ml_cls = rules.classify_reading(values)
        probs, fallback = None, True
    except Exception:  # noqa: BLE001 - never lose a reading because the model crashed
        log.exception("Unexpected model error for reading %s; using rule fallback", reading.id)
        ml_cls = rules.classify_reading(values)
        probs, fallback = None, True

    final = max(ml_cls, thr_cls)
    if hard:
        source = "HARD_LIMIT"
        final = 2
    elif fallback:
        source = "FALLBACK_RULES" if ml_cls >= thr_cls else "THRESHOLD"
    else:
        source = "ML" if ml_cls >= thr_cls else "THRESHOLD"
    pred = Prediction(
        reading_id=reading.id,
        patient_id=patient.id,
        model_version_id=None if fallback else _active_model_version_id(db),
        predicted_class=CLASSES[final],
        ml_class=CLASSES[ml_cls],
        threshold_class=CLASSES[thr_cls],
        source=source,
        probabilities=probs,
        anomaly_score=anomaly,
        anomaly_flag=anomaly_flag,
        explanation=explanation,
        threshold_breaches=breached or None,
        hard_limit_breaches=hard or None,
        is_fallback=fallback,
    )
    return pred, bool(hard)


def _clean(v):
    if v is None:
        return None
    v = float(v)
    return None if math.isnan(v) else v


def process_batch(db: Session, device: Device, readings: list, received_at: datetime | None = None) -> dict:
    s = get_settings()
    received_at = received_at or utcnow()
    patient: Patient = device.patient
    for r in readings:
        if r.device_serial != device.serial or r.patient_mrn != patient.mrn:
            raise IngestAuthError("Reading does not belong to the authenticated device/patient")
    cfg = patient.monitoring_config
    overrides = step_overrides_for(patient.condition_codes)

    seqs = [r.sequence_no for r in readings]
    existing = set(db.scalars(select(SensorReading.sequence_no).where(SensorReading.device_id == device.id, SensorReading.sequence_no.in_(seqs))))
    seen: set[int] = set()
    results, stored, duplicates = [], 0, 0
    state = alert_svc.get_state(db, patient.id)

    for r in sorted(readings, key=lambda x: (x.measured_at, x.sequence_no)):
        if r.sequence_no in existing or r.sequence_no in seen:
            duplicates += 1
            results.append({"sequence_no": r.sequence_no, "status": "DUPLICATE"})
            continue
        seen.add(r.sequence_no)
        history = list(
            db.scalars(
                select(SensorReading)
                .where(SensorReading.patient_id == patient.id, SensorReading.measured_at < r.measured_at)
                .order_by(SensorReading.measured_at.desc())
                .limit(25)
            )
        )[::-1]
        values = {v: _clean(getattr(r, v)) for v in VITALS}
        if not cfg.glucose_enabled:
            values["glucose_mg_dl"] = None
        q = assess_reading(
            values,
            [_row_to_hist(h) for h in history],
            cfg.glucose_enabled,
            measured_at=r.measured_at,
            received_at=received_at,
            late_tolerance_s=s.late_tolerance_seconds,
            future_tolerance_s=s.future_tolerance_seconds,
            max_step_overrides=overrides,
        )
        reading = SensorReading(
            patient_id=patient.id,
            device_id=device.id,
            sequence_no=r.sequence_no,
            measured_at=r.measured_at,
            received_at=received_at,
            battery_pct=r.battery_pct,
            quality_status=q.status,
            quality_detail=q.detail or None,
            gateway_flags=r.gateway_flags or None,
            **values,
        )
        db.add(reading)
        db.flush()
        stored += 1

        result = {"sequence_no": r.sequence_no, "status": "STORED", "reading_id": reading.id, "quality_status": q.status}
        if cfg.status == "PAUSED":
            result["alert_action"] = "MONITORING_PAUSED"
            results.append(result)
            continue

        pred, hard = classify(db, patient, reading, history)
        if pred is not None:
            db.add(pred)
            db.flush()
            result["classification"] = pred.predicted_class
            result["source"] = pred.source
            result["alert_action"] = alert_svc.apply_clinical(db, patient, reading, pred, hard, now=received_at)

        # Sensor health.
        if q.status in UNUSABLE:
            state.consecutive_unusable += 1
            if state.consecutive_unusable >= s.consecutive_faults_for_technical_alert:
                why = ", ".join(f"{k}: {v}" for k, v in q.detail.items() if k in ("missing", "invalid", "artefact", "flatline"))
                action = alert_svc.raise_technical(
                    db,
                    patient,
                    "DATA_QUALITY",
                    f"Sensor data problem: {state.consecutive_unusable} consecutive unusable readings ({q.status}; {why}). "
                    "Check the device; this is not a clinical classification.",
                    now=received_at,
                    reading_id=reading.id,
                )
                result.setdefault("alert_action", f"TECHNICAL_{action}")
        else:
            state.consecutive_unusable = 0
            alert_svc.auto_resolve_technical(db, patient.id, ("DATA_QUALITY",), "Auto-resolved: valid sensor data resumed", now=received_at)
            if q.status == "VALID":
                maybe_enrol_baseline(db, patient)
        results.append(result)

    # Device health from this contact.
    was_offline = device.status == "OFFLINE"
    device.last_seen_at = received_at
    device.status = "ONLINE"
    last_batt = next((r.battery_pct for r in reversed(readings) if r.battery_pct is not None), None)
    if last_batt is not None:
        device.battery_pct = last_batt
    if was_offline:
        alert_svc.auto_resolve_technical(db, patient.id, ("DISCONNECTED",), "Auto-resolved: device reconnected", now=received_at)
    db.commit()
    return {"received": len(readings), "stored": stored, "duplicates": duplicates, "results": results}
