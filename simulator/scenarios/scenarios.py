"""Demonstration scenarios.

A scenario is a timeline of actions (seconds after start). Patients are chosen by role at run time
(for example "a patient with hypertension") so the scenario works with whatever synthetic cohort
was seeded.

Action kinds
------------
episode      start a deterioration episode   {kind, severity: WARNING|CRITICAL, acute}
fault        inject a sensor fault            {fault: artefact|invalid|missing|dropout|flatline, duration (readings), vital}
disconnect   device switched off              {seconds}  -> backend raises a TECHNICAL 'disconnected' alert
outage       uplink (network) outage          {seconds, all: bool} -> readings buffered at the edge, replayed as LATE
duplicate    gateway re-sends acknowledged readings -> backend reports DUPLICATE, stores nothing twice
recover      end any episode for the patient
"""
from __future__ import annotations

SCENARIOS: dict[str, list[dict]] = {
    # Normal monitoring only: every patient stable (random faults at a low rate).
    "normal": [],
    # Scripted live demonstration (≈ 4 minutes at a 5-second interval).
    "demo": [
        {"at": 20, "action": "episode", "who": "any", "kind": "infection", "severity": "WARNING", "acute": False, "label": "Gradual infection -> WARNING"},
        {"at": 45, "action": "episode", "who": "any", "kind": "respiratory", "severity": "CRITICAL", "acute": True, "label": "Acute respiratory deterioration -> CRITICAL alert"},
        {"at": 70, "action": "fault", "who": "any", "fault": "artefact", "vital": "spo2", "duration": 1, "label": "SpO2 probe slip artefact -> flagged, no clinical alert"},
        {"at": 85, "action": "fault", "who": "any", "fault": "dropout", "duration": 8, "label": "Sensor dropout -> MISSING, technical alert"},
        {"at": 110, "action": "outage", "who": "all", "seconds": 40, "label": "Network outage -> edge buffering, LATE replay"},
        {"at": 150, "action": "duplicate", "who": "any", "label": "Gateway retransmission -> duplicates ignored"},
        {"at": 165, "action": "disconnect", "who": "any", "seconds": 60, "label": "Device switched off -> DISCONNECTED technical alert"},
        {"at": 180, "action": "episode", "who": "HTN", "kind": "hypertensive", "severity": "CRITICAL", "acute": False, "label": "Hypertensive crisis (hypertension patient)"},
    ],
    # Heavier load test: everyone gets random episodes and faults.
    "stress": [],
}
