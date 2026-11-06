"""Data-quality assessment: separates sensor/technical problems from clinical deterioration.

Every reading is given exactly one quality status before any clinical classification:

==================  ==========================================================  ===============
Status              Meaning                                                     ML classified?
==================  ==========================================================  ===============
INVALID             A value is physically impossible, or diastolic >= systolic,  No
                    or the timestamp is in the future
MISSING             One or more required vitals are absent                      No (hard limits
                                                                                on present
                                                                                vitals only)
SUSPECT_ARTEFACT    One channel jumped further than physiology allows since     No
                    the last valid reading (spike), or is frozen (flatline)
LATE                Valid values, but arrived later than the tolerance          Yes (flagged)
VALID               Valid values, on time                                       Yes
==================  ==========================================================  ===============

Missing or faulty data is therefore never classified as CRITICAL by the model. A genuine abrupt
change is accepted on the next reading if it persists ("confirmed step change").
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

from .vitals import CORE_VITALS, FLATLINE_WINDOW, MAX_STEP_CHANGE, PLAUSIBLE_BOUNDS, VITALS

VALID = "VALID"
LATE = "LATE"
MISSING = "MISSING"
INVALID = "INVALID"
SUSPECT_ARTEFACT = "SUSPECT_ARTEFACT"
CLASSIFIABLE = (VALID, LATE)
ALL_STATUSES = (VALID, LATE, MISSING, INVALID, SUSPECT_ARTEFACT)

SPIKE_LOOKBACK = 3  # only compare against a valid reading among the last N readings


@dataclass
class QualityResult:
    status: str
    detail: dict = field(default_factory=dict)

    @property
    def classifiable(self) -> bool:
        return self.status in CLASSIFIABLE


def _is_missing(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def step_overrides_for(condition_codes) -> dict[str, float]:
    """Patient-aware artefact tolerance: atrial fibrillation produces large genuine heart-rate swings."""
    return {"heart_rate": 60.0} if "AF" in set(condition_codes) else {}


def required_vitals(glucose_enabled: bool) -> tuple[str, ...]:
    return CORE_VITALS + (("glucose_mg_dl",) if glucose_enabled else ())


def assess_reading(
    values: dict[str, float | None],
    history: list[dict],
    glucose_enabled: bool,
    measured_at: datetime | None = None,
    received_at: datetime | None = None,
    late_tolerance_s: float = 120.0,
    future_tolerance_s: float = 60.0,
    max_step_overrides: dict[str, float] | None = None,
) -> QualityResult:
    """Assess one reading.

    ``history`` holds the patient's previous readings, oldest first, each a dict containing the
    vital values and a ``quality_status`` key (and optionally ``quality_detail``).
    """
    req = required_vitals(glucose_enabled)
    max_step = {**MAX_STEP_CHANGE, **(max_step_overrides or {})}
    detail: dict = {}

    # 1. Timestamp sanity.
    if measured_at is not None and received_at is not None:
        lag = (received_at - measured_at).total_seconds()
        if lag < -future_tolerance_s:
            return QualityResult(INVALID, {"invalid": ["measured_at"], "reason": "timestamp in the future"})
        detail["lag_seconds"] = round(lag, 1)

    # 2. Impossible values.
    invalid = []
    for vital in VITALS:
        v = values.get(vital)
        if _is_missing(v):
            continue
        lo, hi = PLAUSIBLE_BOUNDS[vital]
        if not (lo <= float(v) <= hi):
            invalid.append(vital)
    sbp, dbp = values.get("systolic_bp"), values.get("diastolic_bp")
    if not _is_missing(sbp) and not _is_missing(dbp) and float(dbp) >= float(sbp):
        invalid.append("diastolic_bp>=systolic_bp")
    if invalid:
        detail["invalid"] = invalid
        return QualityResult(INVALID, detail)

    # 3. Missing required vitals.
    missing = [v for v in req if _is_missing(values.get(v))]
    if missing:
        detail["missing"] = missing
        return QualityResult(MISSING, detail)

    # 4. Artefacts: spikes against the last valid reading, and flatlines.
    artefact, confirmed = [], []
    last_valid = None
    for h in reversed(history[-SPIKE_LOOKBACK:]):
        if h.get("quality_status") in CLASSIFIABLE:
            last_valid = h
            break
    prev = history[-1] if history else None
    for vital in req:
        v = float(values[vital])
        if last_valid is not None and not _is_missing(last_valid.get(vital)):
            if abs(v - float(last_valid[vital])) > max_step[vital]:
                # Confirmed if the previous reading was a suspected artefact on this channel at a
                # similar level: the change has persisted, so it is real.
                prev_detail = (prev or {}).get("quality_detail") or {}
                prev_suspect = (prev or {}).get("quality_status") == SUSPECT_ARTEFACT and vital in prev_detail.get(
                    "artefact", []
                )
                if prev_suspect and not _is_missing(prev.get(vital)) and abs(v - float(prev[vital])) <= max_step[vital] / 2:
                    confirmed.append(vital)
                else:
                    artefact.append(vital)
    flatline = []
    for vital in req:
        n = FLATLINE_WINDOW[vital]
        tail = [h.get(vital) for h in history[-(n - 1):]]
        if len(tail) == n - 1 and all(not _is_missing(t) and float(t) == float(values[vital]) for t in tail):
            flatline.append(vital)
    if confirmed:
        detail["confirmed_step_change"] = confirmed
    if artefact or flatline:
        if artefact:
            detail["artefact"] = artefact
        if flatline:
            detail["flatline"] = flatline
        return QualityResult(SUSPECT_ARTEFACT, detail)

    # 5. Lateness (values fine, but delayed in transit, e.g. replayed from the edge buffer).
    if detail.get("lag_seconds") is not None and detail["lag_seconds"] > late_tolerance_s:
        return QualityResult(LATE, detail)
    return QualityResult(VALID, detail)
