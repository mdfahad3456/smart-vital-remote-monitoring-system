"""Synthetic patient cohort and vital-sign stream generator.

ALL OUTPUT IS SYNTHETIC. No real patient data is used or reproduced.

Design (see report, "Dataset and preprocessing"):

* Each synthetic patient has a personal baseline that depends on their conditions (e.g. people
  with hypertension have a higher resting blood pressure, people with atrial fibrillation have a
  faster and more variable heart rate, diabetic patients have glucose readings and meal peaks).
* The patient's *latent clinical state* is driven by deterioration EPISODES (infection,
  respiratory, hypertensive crisis, arrhythmia, hypo- and hyperglycaemia). Each episode has an
  intensity that ramps up (gradual or acute), plateaus and recovers.
* The ground-truth LABEL comes from that latent level, not from thresholds on the observed noisy
  reading:  level >= 0.6 -> CRITICAL, level >= 0.25 -> WARNING, otherwise NORMAL. Warning-only
  episodes peak below 0.6. This avoids the model simply re-learning threshold rules.
* Benign confounders make the task realistic: activity bursts (heart rate and blood pressure rise,
  label stays NORMAL), meal glucose peaks, circadian rhythm, slow drift and measurement noise.
* Sensor FAULTS are injected separately and recorded in a ``fault`` column so the data-quality
  layer can be evaluated: dropouts, single missing values, artefact spikes, flatlines and
  impossible values. Faults never change the latent label.

The same ``PatientStream`` class is used step by step by the live simulator and in batch for the
training dataset, so live data and training data have the same statistical behaviour.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .risk import DIABETES_CODES, assess, context_features
from .vitals import VITALS

STEPS_PER_DAY = 1440  # one reading per simulated minute

FIRST_NAMES = [
    "Alex", "Sam", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Jamie", "Avery", "Quinn",
    "Rowan", "Harper", "Reese", "Skyler", "Emerson", "Finley", "Hayden", "Kendall", "Logan", "Parker",
]
SURNAMES = [
    "Ashdown", "Brookfield", "Calder", "Dunmore", "Elmswood", "Fairholt", "Greywell", "Hartley",
    "Ivers", "Kenward", "Larkspur", "Merriden", "Northcote", "Oakhurst", "Pemberly", "Redmayne",
    "Stanwick", "Thornbury", "Underhill", "Wexcombe",
]

# Survivable outpatient range for the TRUE simulated physiology. Kept well inside the sensor
# plausibility bounds so that genuine deterioration is never mistaken for an impossible value.
PHYSIOLOGICAL_RANGE = {
    "heart_rate": (30, 210),
    "spo2": (72, 100),
    "systolic_bp": (68, 235),
    "diastolic_bp": (38, 140),
    "temperature_c": (33.5, 41.5),
    "glucose_mg_dl": (32, 540),
}

ROUNDING = {"heart_rate": 0, "spo2": 0, "systolic_bp": 0, "diastolic_bp": 0, "temperature_c": 1, "glucose_mg_dl": 0}

EPISODE_TYPES = ("infection", "respiratory", "hypertensive", "arrhythmia", "hypoglycaemia", "hyperglycaemia")
FAULT_TYPES = ("dropout", "missing", "artefact", "flatline", "invalid")


@dataclass
class PatientProfile:
    patient_key: str
    synthetic_name: str
    age: int
    sex: str
    conditions: list[str]
    prior_admissions_12m: int
    baseline: dict[str, float]  # true physiological baseline (generator only)
    recorded_baseline: dict[str, float]  # baseline as measured at enrolment (used by the system)
    noise: dict[str, float]
    risk_score: int = 0
    risk_category: str = "LOW"

    @property
    def glucose_monitored(self) -> bool:
        return bool(set(self.conditions) & DIABETES_CODES)

    def context(self) -> dict[str, float]:
        return context_features(self.conditions, self.age, self.risk_score)


def make_profile(idx: int, rng: np.random.Generator) -> PatientProfile:
    age = int(np.clip(rng.normal(58, 14), 25, 92))
    sex = str(rng.choice(["F", "M"]))
    conds: list[str] = []
    if rng.random() < 0.55:
        conds.append("HTN")
    r = rng.random()
    if r < 0.35:
        conds.append("T2DM")
    elif r < 0.42:
        conds.append("T1DM")
    if rng.random() < 0.28:
        conds.append("AF")
    if not conds:
        conds.append(str(rng.choice(["HTN", "T2DM", "AF"])))
    admissions = int(min(rng.poisson(0.15 + 0.25 * len(conds)), 4))

    htn, af = "HTN" in conds, "AF" in conds
    base = {
        "heart_rate": float(np.clip(rng.normal(72, 7) + (6 if af else 0), 55, 95)),
        "spo2": float(np.clip(rng.normal(97.3, 0.9) - (0.5 if age > 75 else 0), 94.5, 99.5)),
        "systolic_bp": float(np.clip((rng.normal(146, 10) if htn else rng.normal(121, 9)) + 0.15 * (age - 55), 98, 172)),
        "diastolic_bp": float(np.clip(rng.normal(90, 6) if htn else rng.normal(78, 6), 58, 104)),
        "temperature_c": float(np.clip(rng.normal(36.7, 0.15), 36.2, 37.2)),
        "glucose_mg_dl": float("nan"),
    }
    if "T2DM" in conds:
        base["glucose_mg_dl"] = float(np.clip(rng.normal(140, 18), 100, 190))
    elif "T1DM" in conds:
        base["glucose_mg_dl"] = float(np.clip(rng.normal(150, 22), 100, 200))
    noise = {
        "heart_rate": 6.0 if af else 2.5,
        "spo2": 0.8,
        "systolic_bp": 5.0,
        "diastolic_bp": 3.5,
        "temperature_c": 0.08,
        "glucose_mg_dl": 7.0,
    }
    # Enrolment baseline = true baseline + measurement error at the enrolment visit.
    err = {"heart_rate": 2.0, "spo2": 0.4, "systolic_bp": 4.0, "diastolic_bp": 3.0, "temperature_c": 0.1, "glucose_mg_dl": 8.0}
    recorded = {v: (float(round(base[v] + rng.normal(0, err[v]), 1)) if not math.isnan(base[v]) else float("nan")) for v in VITALS}
    name = f"{FIRST_NAMES[idx % len(FIRST_NAMES)]} {SURNAMES[(idx * 7 + 3) % len(SURNAMES)]}"
    score, cat = assess(conds, age, admissions)
    return PatientProfile(
        patient_key=f"SV-{idx + 1:04d}",
        synthetic_name=name,
        age=age,
        sex=sex,
        conditions=sorted(conds),
        prior_admissions_12m=admissions,
        baseline=base,
        recorded_baseline=recorded,
        noise=noise,
        risk_score=score,
        risk_category=cat,
    )


def make_cohort(n: int, seed: int) -> list[PatientProfile]:
    rng = np.random.default_rng(seed)
    return [make_profile(i, rng) for i in range(n)]


@dataclass
class Episode:
    kind: str
    severity: str  # "WARNING" or "CRITICAL"
    start: int
    ramp_up: int
    plateau: int
    ramp_down: int
    max_level: float
    scale: dict[str, float]

    @property
    def end(self) -> int:
        return self.start + self.ramp_up + self.plateau + self.ramp_down

    def intensity(self, t: int) -> float:
        dt = t - self.start
        if dt < 0 or t >= self.end:
            return 0.0
        if dt < self.ramp_up:
            return (dt + 1) / self.ramp_up
        if dt < self.ramp_up + self.plateau:
            return 1.0
        return max(0.0, 1.0 - (dt - self.ramp_up - self.plateau + 1) / self.ramp_down)


def label_from_level(level: float) -> int:
    if level >= 0.6:
        return 2
    if level >= 0.25:
        return 1
    return 0


@dataclass
class _Bump:
    start: int
    length: int
    magnitude: dict[str, float]

    def value(self, t: int) -> float:
        dt = t - self.start
        if dt < 0 or dt >= self.length:
            return 0.0
        half = self.length / 2
        return 1.0 - abs(dt - half) / half


@dataclass
class StreamConfig:
    episode_rate_per_day: float = 3.0
    critical_fraction: float = 0.45
    activity_rate_per_day: float = 3.0
    fault_scale: float = 1.0
    noise_scale: float = 1.0


@dataclass
class PatientStream:
    """Step-by-step generator of one patient's readings."""

    profile: PatientProfile
    rng: np.random.Generator
    config: StreamConfig = field(default_factory=StreamConfig)
    t: int = 0
    episode: Episode | None = None
    refractory_until: int = 0
    activity: _Bump | None = None
    meal: _Bump | None = None
    dropout_until: int = -1
    flatline: dict | None = None
    forced_faults: list = field(default_factory=list)
    drift: dict[str, float] = field(default_factory=lambda: {v: 0.0 for v in VITALS})

    # ----- scenario control (used by the live simulator) -----
    def allowed_episode_types(self) -> list[str]:
        c = set(self.profile.conditions)
        kinds = ["infection", "respiratory"]
        if "HTN" in c:
            kinds.append("hypertensive")
        if "AF" in c:
            kinds.append("arrhythmia")
        if c & DIABETES_CODES:
            kinds += ["hypoglycaemia", "hyperglycaemia"]
        return kinds

    def force_episode(self, kind: str, severity: str, acute: bool = False, plateau: int | None = None) -> Episode:
        if kind not in self.allowed_episode_types():
            raise ValueError(f"{kind} not applicable to {self.profile.patient_key} ({self.profile.conditions})")
        self.episode = self._new_episode(kind, severity, acute, plateau)
        self.activity = None
        return self.episode

    def force_fault(self, kind: str, duration: int = 1, vital: str = "spo2") -> None:
        if kind == "dropout":
            self.dropout_until = self.t + duration
        elif kind == "flatline":
            self.flatline = {"vital": vital, "value": None, "until": self.t + duration}
        else:
            self.forced_faults.append((kind, vital))

    def clear_episode(self) -> None:
        self.episode = None

    # ----- internals -----
    def _weights(self, kinds: list[str]) -> np.ndarray:
        w = np.array([1.5 if k in ("hypertensive", "arrhythmia") else 1.0 for k in kinds])
        return w / w.sum()

    def _new_episode(self, kind: str, severity: str, acute: bool, plateau: int | None = None) -> Episode:
        rng = self.rng
        if kind in ("hypoglycaemia", "hyperglycaemia"):
            acute = False
        ramp_up = int(rng.integers(4, 9)) if acute else int(rng.integers(20, 91))
        return Episode(
            kind=kind,
            severity=severity,
            start=self.t,
            ramp_up=ramp_up,
            plateau=int(plateau if plateau is not None else rng.integers(20, 81)),
            ramp_down=int(rng.integers(20, 61)),
            max_level=1.0 if severity == "CRITICAL" else float(rng.uniform(0.35, 0.5)),
            scale={v: float(rng.uniform(0.75, 1.25)) for v in VITALS},
        )

    def _deviation(self, kind: str) -> dict[str, float]:
        """Full deviation from baseline at latent level 1.0."""
        b = self.profile.baseline
        if kind == "infection":
            return {"temperature_c": 3.0, "heart_rate": 60, "spo2": -9, "systolic_bp": -45, "diastolic_bp": -20}
        if kind == "respiratory":
            return {"spo2": -14, "heart_rate": 35, "temperature_c": 0.6, "systolic_bp": 5}
        if kind == "hypertensive":
            return {"systolic_bp": 100, "diastolic_bp": 50, "heart_rate": 12}
        if kind == "arrhythmia":
            return {"heart_rate": 90, "systolic_bp": -25, "diastolic_bp": -10}
        if kind == "hypoglycaemia":
            return {"glucose_mg_dl": -(b["glucose_mg_dl"] - 50) / 0.6, "heart_rate": 30, "temperature_c": -0.4, "systolic_bp": 10}
        if kind == "hyperglycaemia":
            return {"glucose_mg_dl": (400 - b["glucose_mg_dl"]) / 0.6, "heart_rate": 25, "systolic_bp": -15, "temperature_c": 0.3}
        raise ValueError(kind)

    def step(self) -> dict:
        """Generate the next reading. Returns observed values plus generator ground truth."""
        rng, p, cfg, t = self.rng, self.profile, self.config, self.t

        # Start a random episode?
        if self.episode is not None and t >= self.episode.end:
            self.episode = None
            self.refractory_until = t + 60
        if self.episode is None and t >= self.refractory_until and rng.random() < cfg.episode_rate_per_day / STEPS_PER_DAY:
            kinds = self.allowed_episode_types()
            kind = str(rng.choice(kinds, p=self._weights(kinds)))
            sev = "CRITICAL" if rng.random() < cfg.critical_fraction else "WARNING"
            self.episode = self._new_episode(kind, sev, acute=rng.random() < 0.3)

        level = self.episode.intensity(t) * self.episode.max_level if self.episode else 0.0
        label = label_from_level(level)

        # Benign confounders.
        if self.activity is None and level == 0 and rng.random() < cfg.activity_rate_per_day / STEPS_PER_DAY:
            self.activity = _Bump(t, int(rng.integers(8, 21)), {"heart_rate": rng.uniform(15, 35), "systolic_bp": rng.uniform(8, 20), "temperature_c": 0.1})
        if self.activity is not None and t >= self.activity.start + self.activity.length:
            self.activity = None
        if p.glucose_monitored and self.meal is None and rng.random() < 3.0 / STEPS_PER_DAY:
            self.meal = _Bump(t, int(rng.integers(60, 121)), {"glucose_mg_dl": rng.uniform(40, 80)})
        if self.meal is not None and t >= self.meal.start + self.meal.length:
            self.meal = None

        phase = 2 * math.pi * ((t % STEPS_PER_DAY) / STEPS_PER_DAY) - math.pi / 2
        circ = {"heart_rate": 4 * math.sin(phase), "systolic_bp": 6 * math.sin(phase), "diastolic_bp": 3 * math.sin(phase), "temperature_c": 0.25 * math.sin(phase)}
        innov = {"heart_rate": 0.3, "spo2": 0.05, "systolic_bp": 0.5, "diastolic_bp": 0.35, "temperature_c": 0.01, "glucose_mg_dl": 1.2}
        dev = self._deviation(self.episode.kind) if self.episode else {}

        true_v: dict[str, float | None] = {}
        for v in VITALS:
            if v == "glucose_mg_dl" and not p.glucose_monitored:
                true_v[v] = None
                continue
            self.drift[v] = 0.995 * self.drift[v] + rng.normal(0, innov[v])
            x = p.baseline[v] + circ.get(v, 0.0) + self.drift[v]
            if self.episode is not None:
                x += level * dev.get(v, 0.0) * self.episode.scale[v]
            if self.activity is not None:
                x += self.activity.value(t) * self.activity.magnitude.get(v, 0.0)
            if self.meal is not None:
                x += self.meal.value(t) * self.meal.magnitude.get(v, 0.0)
            lo, hi = PHYSIOLOGICAL_RANGE[v]
            true_v[v] = float(np.clip(x, lo, hi))

        obs: dict[str, float | None] = {}
        for v in VITALS:
            if true_v[v] is None:
                obs[v] = None
                continue
            sd = p.noise[v] * cfg.noise_scale
            if v == "heart_rate" and self.episode is not None and self.episode.kind == "arrhythmia":
                sd += 7 * level
            x = true_v[v] + rng.normal(0, sd)
            if v == "spo2":
                x = min(x, 100.0)
            obs[v] = round(x, ROUNDING[v]) if ROUNDING[v] else float(round(x))
        if obs["diastolic_bp"] is not None and obs["systolic_bp"] is not None and obs["diastolic_bp"] >= obs["systolic_bp"] - 10:
            obs["diastolic_bp"] = obs["systolic_bp"] - 10

        fault = self._apply_faults(obs)
        self.t += 1
        return {
            "step": t,
            **obs,
            "true_level": round(level, 4),
            "label": label,
            "episode_type": self.episode.kind if (self.episode and level > 0) else "",
            "activity": bool(self.activity is not None and self.activity.value(t) > 0),
            "fault": fault,
        }

    def _apply_faults(self, obs: dict) -> str:
        rng, fs, t = self.rng, self.config.fault_scale, self.t
        monitored = [v for v in VITALS if obs[v] is not None]
        # Forced faults (demo scenarios) first.
        if self.forced_faults:
            kind, vital = self.forced_faults.pop(0)
            return self._inject(kind, obs, vital)
        if t < self.dropout_until:
            for v in monitored:
                obs[v] = None
            return "dropout"
        if self.flatline is not None:
            fl = self.flatline
            if t >= fl["until"]:
                self.flatline = None
            else:
                if fl["value"] is None:
                    fl["value"] = obs[fl["vital"]]
                obs[fl["vital"]] = fl["value"]
                return "flatline"
        if rng.random() < fs * 1.0 / STEPS_PER_DAY:
            self.dropout_until = t + int(rng.integers(5, 31))
            for v in monitored:
                obs[v] = None
            return "dropout"
        if rng.random() < fs * 0.3 / STEPS_PER_DAY:
            self.flatline = {"vital": str(rng.choice(["heart_rate", "spo2", "systolic_bp"])), "value": None, "until": t + int(rng.integers(15, 41))}
            self.flatline["value"] = obs[self.flatline["vital"]]
            return "flatline"
        if rng.random() < fs * 0.002:
            return self._inject("artefact", obs, str(rng.choice(["spo2", "heart_rate", "systolic_bp"])))
        if rng.random() < fs * 0.0007:
            return self._inject("invalid", obs, str(rng.choice(["spo2", "temperature_c", "heart_rate"])))
        for v in monitored:
            if rng.random() < fs * 0.004:
                obs[v] = None
                return "missing"
        return ""

    def _inject(self, kind: str, obs: dict, vital: str) -> str:
        rng = self.rng
        if kind == "missing":
            obs[vital] = None
        elif kind == "artefact":
            if vital == "spo2":
                obs["spo2"] = float(round(rng.uniform(60, 78)))  # probe slipped
            elif vital == "heart_rate":
                obs["heart_rate"] = float(round(obs["heart_rate"] * rng.choice([0.45, 1.9])))  # motion artefact
            else:
                obs["systolic_bp"] = float(round(obs["systolic_bp"] + rng.uniform(55, 80)))  # cuff artefact
        elif kind == "invalid":
            if vital == "spo2":
                obs["spo2"] = float(round(rng.uniform(102, 110)))
            elif vital == "temperature_c":
                obs["temperature_c"] = round(float(rng.uniform(44, 46)), 1)
            else:
                obs["heart_rate"] = float(round(rng.uniform(260, 300)))
        return kind


def simulate_patient(profile: PatientProfile, n_steps: int, seed: int, config: StreamConfig | None = None) -> pd.DataFrame:
    stream = PatientStream(profile, np.random.default_rng(seed), config or StreamConfig())
    rows = [stream.step() for _ in range(n_steps)]
    df = pd.DataFrame(rows)
    df.insert(0, "patient_key", profile.patient_key)
    return df


def simulate_cohort(profiles: list[PatientProfile], n_steps: int, seed: int, config: StreamConfig | None = None) -> pd.DataFrame:
    frames = [simulate_patient(p, n_steps, seed * 1000 + i, config) for i, p in enumerate(profiles)]
    return pd.concat(frames, ignore_index=True)


def profiles_frame(profiles: list[PatientProfile]) -> pd.DataFrame:
    rows = []
    for p in profiles:
        r = {
            "patient_key": p.patient_key,
            "synthetic_name": p.synthetic_name,
            "age": p.age,
            "sex": p.sex,
            "conditions": ";".join(p.conditions),
            "prior_admissions_12m": p.prior_admissions_12m,
            "risk_score": p.risk_score,
            "risk_category": p.risk_category,
        }
        for v in VITALS:
            r[f"baseline_{v}"] = p.recorded_baseline[v]
        rows.append(r)
    return pd.DataFrame(rows)
