"""Simulated multi-parameter wearable for one synthetic patient.

Wraps the shared generator (smartvitals_core.generator.PatientStream) so live readings follow the
same physiology, episodes and fault model as the training data. Each reading gets a device
timestamp and a sequence number (milliseconds since epoch, unique per device).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

import numpy as np

from smartvitals_core.generator import PatientProfile, PatientStream, StreamConfig


@dataclass
class Wearable:
    profile: PatientProfile
    serial: str
    seed: int
    config: StreamConfig = field(default_factory=lambda: StreamConfig(episode_rate_per_day=0.0, fault_scale=0.5))
    battery_pct: float = 100.0
    stream: PatientStream = field(init=False)
    last_seq: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        self.stream = PatientStream(self.profile, np.random.default_rng(self.seed), self.config)
        self.battery_pct = float(np.random.default_rng(self.seed).uniform(55, 100))

    def read(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        g = self.stream.step()
        seq = int(now.timestamp() * 1000)
        if seq <= self.last_seq:
            seq = self.last_seq + 1
        self.last_seq = seq
        self.battery_pct = max(5.0, self.battery_pct - 0.002)
        reading = {
            "device_serial": self.serial,
            "patient_mrn": self.profile.patient_key,
            "sequence_no": seq,
            "measured_at": now.isoformat(),
            "battery_pct": round(self.battery_pct, 1),
            "gateway_flags": [],
        }
        for v in ("heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature_c", "glucose_mg_dl"):
            reading[v] = g[v]
        # Ground truth from the generator, kept locally for demo logging only (never sent).
        truth = {"label": g["label"], "episode_type": g["episode_type"], "fault": g["fault"]}
        return {"reading": reading, "truth": truth}
