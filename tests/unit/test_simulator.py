"""Unit tests for the IoT simulator components (wearable and scenario definitions)."""
from __future__ import annotations

from scenarios.scenarios import SCENARIOS
from sensors.wearable import Wearable

from smartvitals_core.generator import make_cohort


def test_wearable_reading_contract():
    """TC-U17 | Simulated wearable emits complete, timestamped, patient-linked readings | Input: 20 readings from a diabetic and a non-diabetic synthetic patient | Expected: patient MRN, device serial, increasing sequence numbers, ISO timestamps; glucose only for the diabetic"""
    profiles = make_cohort(12, 2026)
    diabetic = next(p for p in profiles if p.glucose_monitored)
    other = next(p for p in profiles if not p.glucose_monitored)
    for prof in (diabetic, other):
        w = Wearable(prof, "DEV-TEST", seed=1)
        out = [w.read()["reading"] for _ in range(20)]
        seqs = [r["sequence_no"] for r in out]
        assert seqs == sorted(seqs) and len(set(seqs)) == 20
        assert all(r["patient_mrn"] == prof.patient_key and r["device_serial"] == "DEV-TEST" and "T" in r["measured_at"] for r in out)
        has_glucose = any(r["glucose_mg_dl"] is not None for r in out)
        assert has_glucose == prof.glucose_monitored


def test_scenarios_and_forced_episode():
    """TC-U18 | Demo scenario is well-formed and can force a critical episode | Input: 'demo' scenario; force acute respiratory CRITICAL on a wearable | Expected: valid actions in time order; latent label reaches CRITICAL within the ramp"""
    demo = SCENARIOS["demo"]
    assert [a["at"] for a in demo] == sorted(a["at"] for a in demo)
    assert {a["action"] for a in demo} <= {"episode", "fault", "disconnect", "outage", "duplicate", "recover"}
    w = Wearable(make_cohort(1, 5)[0], "DEV-X", seed=3)
    ep = w.stream.force_episode("respiratory", "CRITICAL", acute=True)
    labels = [w.read()["truth"]["label"] for _ in range(ep.ramp_up + 5)]
    assert 2 in labels
