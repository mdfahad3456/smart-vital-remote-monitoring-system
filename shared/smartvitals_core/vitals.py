"""Vital-sign definitions, plausibility bounds, default thresholds and hard safety limits.

Sources for default thresholds (see docs/report/references.md):
* Heart rate, SpO2 (scale 1), systolic BP and temperature bands follow the Royal College of
  Physicians (2017) NEWS2 parameter bands.
* Severe hypertension (systolic >= 180 or diastolic >= 120 mmHg) follows NICE NG136.
* Hypoglycaemia levels (< 70 mg/dL level 1, < 54 mg/dL level 2) follow the American Diabetes
  Association Standards of Care. Hyperglycaemia warning (> 250) and critical (> 400) values are
  a documented project ASSUMPTION, not taken from a single guideline.

These are defaults for an educational prototype. Clinicians can override them per patient.
"""
from __future__ import annotations

from dataclasses import dataclass

VITALS: tuple[str, ...] = ("heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature_c", "glucose_mg_dl")
CORE_VITALS: tuple[str, ...] = ("heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature_c")

VITAL_LABELS = {
    "heart_rate": "Heart rate (bpm)",
    "spo2": "SpO2 (%)",
    "systolic_bp": "Systolic BP (mmHg)",
    "diastolic_bp": "Diastolic BP (mmHg)",
    "temperature_c": "Temperature (°C)",
    "glucose_mg_dl": "Glucose (mg/dL)",
}

# Short codes used in the patient_thresholds table.
VITAL_CODES = {
    "heart_rate": "HR",
    "spo2": "SPO2",
    "systolic_bp": "SBP",
    "diastolic_bp": "DBP",
    "temperature_c": "TEMP",
    "glucose_mg_dl": "GLUCOSE",
}
CODE_TO_VITAL = {v: k for k, v in VITAL_CODES.items()}

# Values outside these bounds cannot come from a working sensor on a living patient: INVALID.
PLAUSIBLE_BOUNDS: dict[str, tuple[float, float]] = {
    "heart_rate": (20, 250),
    "spo2": (50, 100),
    "systolic_bp": (50, 260),
    "diastolic_bp": (25, 160),
    "temperature_c": (30.0, 43.0),
    "glucose_mg_dl": (20, 600),
}

# Largest change between consecutive readings that is physiologically plausible at the
# simulator's reading step. A bigger jump on one channel is treated as a suspected artefact
# until it is confirmed by the next reading.
MAX_STEP_CHANGE: dict[str, float] = {
    "heart_rate": 40,
    "spo2": 7,
    "systolic_bp": 45,
    "diastolic_bp": 30,
    "temperature_c": 1.0,
    "glucose_mg_dl": 80,
}

# Number of identical consecutive values (including the current one) that counts as a flatline.
FLATLINE_WINDOW: dict[str, int] = {
    "heart_rate": 10,
    "spo2": 20,
    "systolic_bp": 10,
    "diastolic_bp": 10,
    "temperature_c": 15,
    "glucose_mg_dl": 10,
}


@dataclass(frozen=True)
class Threshold:
    """Alert band for one vital. A bound of ``None`` means 'not used'.

    value < critical_low or value > critical_high  -> CRITICAL
    value < warning_low  or value > warning_high   -> WARNING
    """

    warning_low: float | None
    warning_high: float | None
    critical_low: float | None
    critical_high: float | None

    def classify(self, value: float | None) -> int:
        if value is None:
            return 0
        if (self.critical_low is not None and value < self.critical_low) or (
            self.critical_high is not None and value > self.critical_high
        ):
            return 2
        if (self.warning_low is not None and value < self.warning_low) or (
            self.warning_high is not None and value > self.warning_high
        ):
            return 1
        return 0

    def is_ordered(self) -> bool:
        seq = [self.critical_low, self.warning_low, self.warning_high, self.critical_high]
        present = [x for x in seq if x is not None]
        return all(a <= b for a, b in zip(present, present[1:]))


DEFAULT_THRESHOLDS: dict[str, Threshold] = {
    # NEWS2: HR <=40 scores 3, 41-50 scores 1, 111-130 scores 2, >=131 scores 3.
    "heart_rate": Threshold(warning_low=50, warning_high=110, critical_low=40, critical_high=130),
    # NEWS2 scale 1: 94-95 scores 1, 92-93 scores 2, <=91 scores 3.
    "spo2": Threshold(warning_low=94, warning_high=None, critical_low=91, critical_high=None),
    # NEWS2: <=90 scores 3, 91-100 scores 2; NICE NG136 severe hypertension >=180; NEWS2 >=220 scores 3.
    "systolic_bp": Threshold(warning_low=100, warning_high=180, critical_low=90, critical_high=220),
    # NICE NG136 severe hypertension diastolic >=120.
    "diastolic_bp": Threshold(warning_low=50, warning_high=110, critical_low=40, critical_high=120),
    # NEWS2: <=35.0 scores 3, 35.1-36.0 scores 1, 38.1-39.0 scores 1, >=39.1 scores 2.
    "temperature_c": Threshold(warning_low=36.0, warning_high=38.0, critical_low=35.0, critical_high=39.0),
    # ADA hypoglycaemia level 1 <70, level 2 <54; hyperglycaemia bounds are a project assumption.
    "glucose_mg_dl": Threshold(warning_low=70, warning_high=250, critical_low=54, critical_high=400),
}

# Absolute safety limits. Not configurable per patient. A valid reading beyond any of these
# is CRITICAL immediately (bypasses the persistence rule), because waiting is never safe here.
HARD_LIMITS: dict[str, tuple[float | None, float | None]] = {
    "heart_rate": (35, 160),
    "spo2": (85, None),
    "systolic_bp": (80, 230),
    "diastolic_bp": (None, 130),
    "temperature_c": (34.0, 40.5),
    "glucose_mg_dl": (45, 500),
}

CLASSES: tuple[str, ...] = ("NORMAL", "WARNING", "CRITICAL")


def class_name(idx: int) -> str:
    return CLASSES[int(idx)]


def class_index(name: str) -> int:
    return CLASSES.index(name)


def hard_limit_breaches(values: dict[str, float | None]) -> list[str]:
    """Return the vitals that breach an absolute safety limit."""
    out = []
    for vital, (lo, hi) in HARD_LIMITS.items():
        v = values.get(vital)
        if v is None:
            continue
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            out.append(vital)
    return out


def threshold_breaches(values: dict[str, float | None], thresholds: dict[str, Threshold]) -> tuple[int, dict[str, str]]:
    """Classify values against (patient-specific) thresholds.

    Returns the highest class reached and a mapping vital -> 'WARNING'/'CRITICAL' for breached vitals.
    """
    worst = 0
    breached: dict[str, str] = {}
    for vital, thr in thresholds.items():
        c = thr.classify(values.get(vital))
        if c > 0:
            breached[vital] = CLASSES[c]
            worst = max(worst, c)
    return worst, breached
