"""End-to-end system test of the scripted demo scenario, through the public APIs only.

    python scripts/verify_demo.py --out docs/evidence/test-results/e2e_demo_verification.json

Run after the simulator has executed the 'demo' scenario (≈ 4 minutes). It reads the simulator's
scenario timeline and checks, via the clinical API (as the administrator), that each scripted event
produced exactly the expected system behaviour. Results (pass/fail + observed data) are written to
JSON as evidence. Nothing here writes to the system.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone

import requests

API = os.getenv("API_URL", "http://localhost:8000") + "/api/v1"
SIM = os.getenv("SIMULATOR_CONTROL_URL", "http://localhost:8100")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/evidence/test-results/e2e_demo_verification.json")
    args = ap.parse_args()
    tok = requests.post(f"{API}/auth/login", json={"username": "admin", "password": os.getenv("DEMO_ADMIN_PASSWORD", "Admin#2026")}, timeout=10).json()["access_token"]
    H = {"Authorization": f"Bearer {tok}"}
    sim = requests.get(f"{SIM}/status", timeout=10).json()
    timeline, started = sim["timeline"], sim["started_at"]
    patients = {p["mrn"]: p for p in requests.get(f"{API}/patients", headers=H, timeout=10).json()}
    alerts = requests.get(f"{API}/alerts", headers=H, params={"limit": 1000}, timeout=10).json()
    def readings(mrn):
        return requests.get(f"{API}/patients/{patients[mrn]['id']}/readings", headers=H, params={"from": started, "limit": 10000}, timeout=10).json()

    def live_alerts(mrn, **kw):
        # Only alerts raised during this live simulator run (not the synthetic history backfill).
        return [a for a in alerts if a["patient_mrn"] == mrn and a["first_seen_at"] >= started and all(a[k] == v for k, v in kw.items())]

    checks = []

    def check(name, ok, observed):
        checks.append({"check": name, "result": "PASS" if ok else "FAIL", "observed": observed})

    for ev in timeline:
        mrn, label = ev["patient"], ev["label"]
        if "respiratory" in label:
            crit = live_alerts(mrn, alert_type="CLINICAL", severity="CRITICAL")
            check(f"{label} [{mrn}]", len(crit) == 1, {"critical_alerts": len(crit), "message": crit[0]["message"] if crit else None, "occurrences": crit[0]["occurrence_count"] if crit else None})
        elif "infection" in label:
            cl = live_alerts(mrn, alert_type="CLINICAL")
            rs = readings(mrn)
            warn = sum(1 for r in rs if r["classification"] == "WARNING")
            check(f"{label} [{mrn}]", warn > 0 and len(cl) <= 2, {"warning_readings": warn, "clinical_alerts": [(a["severity"], a["status"]) for a in cl]})
        elif "Hypertensive" in label:
            rs = readings(mrn)
            cls = [r["classification"] for r in rs[-60:]]
            cl = live_alerts(mrn, alert_type="CLINICAL")
            check(f"{label} [{mrn}]", any(c in ("WARNING", "CRITICAL") for c in cls) and len(cl) == 1, {"recent_classes": {c: cls.count(c) for c in set(cls)}, "clinical_alerts": [(a["severity"], a["status"], a["occurrence_count"]) for a in cl]})
        elif "artefact" in label:
            rs = readings(mrn)
            susp = [r for r in rs if r["quality_status"] == "SUSPECT_ARTEFACT"]
            cl = live_alerts(mrn, alert_type="CLINICAL")
            check(f"{label} [{mrn}]", len(susp) >= 1 and all(r["classification"] is None for r in susp) and not cl, {"suspect_readings": [(r["spo2"], r["quality_status"], r["classification"]) for r in susp], "clinical_alerts": len(cl)})
        elif "dropout" in label:
            rs = readings(mrn)
            miss = [r for r in rs if r["quality_status"] == "MISSING"]
            tech = live_alerts(mrn, alert_type="TECHNICAL", reason_code="DATA_QUALITY")
            cl = live_alerts(mrn, alert_type="CLINICAL")
            check(f"{label} [{mrn}]", len(miss) >= 5 and all(r["classification"] is None for r in miss) and len(tech) == 1 and not cl, {"missing_readings": len(miss), "technical_alert": [(a["status"], a["resolution_note"]) for a in tech], "clinical_alerts": len(cl)})
        elif "outage" in label:
            stat = requests.get(f"{SIM}/status", timeout=10).json()["patients"]
            buffered = sum(p["buffered"] for p in stat)
            local = sum(p["stats"]["local_alerts"] for p in stat)
            late = sum(1 for m in patients for r in readings(m) if r["quality_status"] == "LATE")
            no_contact = [a for a in alerts if a["reason_code"] == "DISCONNECTED" and ev["at"] <= a["first_seen_at"] <= ev["at"][:11] + "23:59:59"]
            check(
                f"{label} [all gateways]",
                buffered == 0 and late > 0,
                {
                    "readings_still_buffered_after_recovery": buffered,
                    "late_readings_replayed": late,
                    "edge_local_alerts_during_outage": local,
                    "no_contact_technical_alerts_raised": len({a["patient_mrn"] for a in no_contact}),
                    "acked_total": sum(p["stats"]["acked"] for p in stat),
                },
            )
        elif "retransmission" in label:
            check(f"{label} [{mrn}]", "duplicates" in ev["result"] and '"stored": 0' in ev["result"], {"simulator_result": ev["result"]})
        elif "switched off" in label:
            # Only alerts raised after this event (the earlier network outage also, correctly, caused
            # 'no contact' alerts for every gateway, because the cloud cannot tell the two apart).
            tech = [a for a in live_alerts(mrn, alert_type="TECHNICAL", reason_code="DISCONNECTED") if a["first_seen_at"] >= ev["at"]]
            cl = [a for a in live_alerts(mrn, alert_type="CLINICAL")]
            check(f"{label} [{mrn}]", len(tech) == 1 and not cl, {"disconnected_alert": [(a["status"], a["message"][:90], a["resolution_note"]) for a in tech], "clinical_alerts": len(cl)})
    summary = {"run_at": datetime.now(timezone.utc).isoformat(), "passed": sum(c["result"] == "PASS" for c in checks), "total": len(checks), "checks": checks}
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as fh:
        json.dump(summary, fh, indent=2, default=str)
    for c in checks:
        print(f"{c['result']}: {c['check']}")
    print(f"{summary['passed']}/{summary['total']} end-to-end checks passed -> {args.out}")


if __name__ == "__main__":
    main()
