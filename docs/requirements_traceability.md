# Requirements traceability matrix

Final version, 6 November 2026. Status values: `Evidenced` (implemented, tested, evidence captured), `Implemented` (works, evidence partial), `Partial`, `Not done`.
Requirement wording: `docs/stage-1-2/01_assessment_understanding_and_requirements.md`. Test IDs: `docs/evidence/test-results/test_cases.md` (generated from the real test run). Screenshot prefixes refer to `docs/evidence/screenshots/`.

| Req ID | Requirement (short) | Status | Code location | Evidence | Test ID(s) | Outstanding |
|---|---|---|---|---|---|---|
| FR-PM-01 | Patient record fields | Evidenced | `backend/app/models` (Patient), `services/patients.py` | A1_patients, B1_patient | TC-I02 | — |
| FR-PM-02 | Low/Medium/High risk | Evidenced | `shared/smartvitals_core/risk.py` | A1_overview | TC-U11, TC-I02 | — |
| FR-PM-03 | Documented, recalculated risk rule | Evidenced | `risk.py`, `services/patients.py::recalculate_risk` | Report §10.3 | TC-U11 | — |
| FR-PM-04 | Synthetic seed patients | Evidenced | `backend/app/db/seed.py` | A1_patients | all integration tests | — |
| FR-PM-05 | Admin manages patients, assigns clinicians | Evidenced | `api/v1/patients.py` | E1_admin | TC-I02, TC-I04, TC-S11 | — |
| FR-PM-06 | Glucose only for diabetic patients | Evidenced | `services/patients.py`, `quality.py` | B1_patient (no glucose), E3_portal (glucose) | TC-U03, TC-U17, TC-I19 | — |
| FR-IOT-01 | Five simulated vitals | Evidenced | `generator.py`, `simulator/sensors` | screenshots | TC-U16, TC-U17 | — |
| FR-IOT-02 | Patient ID, device ID, timestamp | Evidenced | `schemas` ReadingIn, `wearable.py` | DB schema | TC-U17, TC-I16 | — |
| FR-IOT-03 | Multiple patients simultaneously | Evidenced | `simulator/run_simulator.py` (thread per patient) | e2e demo (12 patients, 1,104 readings) | e2e | — |
| FR-IOT-04 | Configurable interval | Evidenced | `monitoring_configs`, `/ingest/config` | E1_config | TC-I22 | — |
| FR-IOT-05 | Scenario control | Evidenced | `simulator/scenarios`, control API | C1_simulator | TC-U18, e2e | — |
| FR-IOT-06 | Fault injection | Evidenced | `generator.py`, simulator | C1/C2 screenshots | e2e, TC-M05 | — |
| FR-IOT-07 | Edge store-and-forward | Evidenced | `simulator/gateway/edge_gateway.py` | C1_simulator (buffers) | TC-R06, TC-R07, TC-R09, e2e | — |
| FR-IOT-08 | Idempotent ingestion | Evidenced | unique (device, seq), `ingestion.py` | e2e (5 duplicates) | TC-I15, TC-R08 | — |
| FR-IOT-09 | Data-quality status | Evidenced | `shared/smartvitals_core/quality.py` | report §13.7 | TC-U01–U08 | — |
| FR-ML-01 | N/W/C classifier | Evidenced | `ml/training/train.py`, `ml_runtime/model_service.py` | ml/reports | TC-M01, TC-I05–I07 | — |
| FR-ML-02 | ≥ 2 approaches compared | Evidenced | `train.py` (4 models + rules + IF) | model_comparison.md | TC-M02 | — |
| FR-ML-03 | Synthetic data labelled | Evidenced | `is_synthetic`, metadata, disclaimers | everywhere | — | — |
| FR-ML-04 | Preprocessing, missing values, features | Evidenced | `ml/training/dataset.py`, `features.py` | report §11 | TC-U12, TC-U13 | — |
| FR-ML-05 | Patient-level split | Evidenced | `train.py` | metrics.json split | TC-M03 | — |
| FR-ML-06 | Accuracy, P, R, F1, confusion matrix | Evidenced | `train.py` | figures, metrics.json | TC-M02 | — |
| FR-ML-07 | Justified selection + limitations | Evidenced | `train.py` selection | report §13, §20 | TC-M04 | — |
| FR-ML-08 | Saved, versioned, loaded | Evidenced | `ml/models/`, `model_versions` table | E1_model | TC-M01, TC-I01 | — |
| FR-ML-09 | Probabilities + explanation stored | Evidenced | `ml_predictions`, `model_service.explain` | B1_patient ("why flagged") | TC-I21 (latest) | SHAP not used (occlusion instead) |
| FR-ML-10 | Safe prediction fallback | Evidenced | `ingestion.classify` | health endpoint | TC-R03, TC-R04 | — |
| FR-AL-01 | Auto alert on Critical | Evidenced | `services/alerts.py` | B1_alerts | TC-I07, TC-I08 | — |
| FR-AL-02 | Alert content (ID, vitals, time, clinician) | Evidenced | Alert model | B1_alerts | TC-I07 | — |
| FR-AL-03 | Stored + shown prominently | Evidenced | alerts table, overview banner | B1_overview | TC-I07, TC-I21 | — |
| FR-AL-04 | Warning alerts | Evidenced | alert policy | — | TC-I06 | — |
| FR-AL-05 | Duplicate suppression | Evidenced | `alerting.py` + partial unique index | e2e (57 occurrences, 1 alert) | TC-I09, TC-U15 | — |
| FR-AL-06 | Escalation | Evidenced | `alerting.py` | alert events | TC-I09 | — |
| FR-AL-07 | Lifecycle (ack/resolve) | Evidenced | `api/v1/alerts.py` | F2_ack | TC-I20, TC-S09 | — |
| FR-AL-08 | Technical alerts | Evidenced | `ingestion.py`, `monitor.py` | F1_alerts, C2 | TC-I10, TC-R05 | — |
| FR-AL-09 | Persistence + hard-limit bypass | Evidenced | `alerting.py`, `vitals.HARD_LIMITS` | alert_evaluation.md | TC-U14, TC-I08 | — |
| FR-DB-01 | Overview | Evidenced | `dashboard/views/overview.py` | A1/B1/D1 overview | TC-I21 | — |
| FR-DB-02 | Patient list/profile | Evidenced | `views/patients.py`, `patient_detail.py` | A1_patients, E2_patients | — | — |
| FR-DB-03 | Detail, history, trends, previous alerts, status | Evidenced | `views/patient_detail.py`, `components/charts.py` | B1/C1/C2/E1 patient | TC-I17 | — |
| FR-DB-04 | Alerts view | Evidenced | `views/alerts.py` | B1_alerts, E1_alerts_history | — | — |
| FR-DB-05 | Configuration | Evidenced | `views/configuration.py`, `views/admin.py` | E1_config, E1_admin | TC-I18, TC-I22 | — |
| FR-DB-06 | Live refresh | Evidenced | `st.fragment(run_every=…)` | sequential screenshots | TC-I21 | No automated UI test |
| FR-DB-07 | Sensor vs clinical distinction | Evidenced | quality badges, grey markers, technical alerts | C1, C2, F1 | — | — |
| FR-DB-08 | Explanation panel | Evidenced | `patient_detail.py` | B1_patient | — | — |
| FR-SEC-01 | Authentication | Evidenced | `api/v1/auth.py`, `core/security.py` | A1_login | TC-S01, TC-S02, TC-S06 | — |
| FR-SEC-02 | Roles | Evidenced | `api/deps.py` | — | TC-S11 | — |
| FR-SEC-03 | Argon2id | Evidenced | `core/security.py` | — | TC-S04 | — |
| FR-SEC-04 | Protected endpoints | Evidenced | deps on all routers | — | TC-S05 | — |
| FR-SEC-05 | Clinician sees own patients only | Evidenced | `deps.load_accessible_patient` | E2_access | TC-S07, TC-S08, TC-S09 | — |
| FR-SEC-06 | Device credentials | Evidenced | `deps.get_device`, HMAC keys | — | TC-I16 | Per-device stored secrets (future) |
| FR-SEC-07 | Audit log | Evidenced | `services/audit.py` | E1_audit | TC-S08, TC-I18 | — |
| FR-SEC-08 | Patient view (optional) | Evidenced | `views/my_health.py` | E3_portal | TC-S10 | — |
| FR-HD-01 | Historical storage | Evidenced | readings, predictions, alerts, events | — | TC-I17 | — |
| FR-HD-02 | Trend charts | Evidenced | `components/charts.py` | B1/E1 patient | — | — |
| FR-HD-03 | Time-range filter | Evidenced | `patient_detail.py`, `/readings?from&to` | screenshots | TC-I17 | — |
| FR-HD-04 | Gaps and alert markers | Evidenced | `charts.py` | C2_dropout | — | — |
| FR-ER-01 | Missing ≠ Critical | Evidenced | `ingestion.classify` | C2 | TC-I10, TC-I11, TC-U02 | — |
| FR-ER-02 | Delayed readings | Evidenced | `quality.py` LATE, ordering | e2e (30 LATE) | TC-I14, TC-U07 | — |
| FR-ER-03 | Invalid values | Evidenced | `quality.py`, Pydantic | — | TC-I13, TC-U04 | — |
| FR-ER-04 | Disconnection detection | Evidenced | `services/monitor.py` | F1_alerts | TC-R05 | — |
| FR-ER-05 | Network interruption | Evidenced | edge buffer | C1_simulator, e2e | TC-R06 | — |
| FR-ER-06 | Duplicates | Evidenced | unique constraint | e2e | TC-I15, TC-R08 | — |
| FR-ER-07 | Database errors | Evidenced | transaction per batch, 503 handlers | — | TC-R01, TC-R02 | — |
| FR-ER-08 | Model errors | Evidenced | fallback | — | TC-R03, TC-R04 | — |
| NFR-01 | Latency ≤ 5 s | Implemented | synchronous ingest + 5 s refresh | report §8 | — | Not load-measured end to end |
| NFR-02 | Inference < 50 ms | Evidenced | — | 1.9 ms median | metrics.json | — |
| NFR-03 | ≥ 10 patients | Evidenced | simulator | 12 patients live | e2e | No 50-patient load test run |
| NFR-04 | No lost readings in outages | Evidenced | edge buffer | 0 buffered after outage | TC-R06, e2e | — |
| NFR-05 | Graceful ML failure | Evidenced | fallback | — | TC-R03 | — |
| NFR-06 | OWASP API risks considered | Evidenced | report §17 | — | TC-S05–S14 | TLS, rate limiting (future) |
| NFR-07 | Synthetic only; minimisation | Evidenced | — | report §18 | — | Retention job (future) |
| NFR-08 | Usability; text + colour | Implemented | `components/ui.py` | screenshots | — | No user testing |
| NFR-09 | Maintainability | Evidenced | modular code, shared core | 87 % coverage | all | — |
| NFR-10 | One-command start | Partial | `docker-compose.yml` (validated) | — | — | **Build images on your machine (registry blocked in dev sandbox)** |
| NFR-11 | Reproducibility | Evidenced | seeds, dataset hash | metrics.json | TC-U16 | — |
| NFR-12 | Sustainability measured | Evidenced | — | report §19 (size, latency, runtime) | — | — |
| NFR-13 | Disclaimer on screens | Evidenced | footer, login, API description | all screenshots | TC-I01 | — |
| NFR-14 | Genuine evidence | Evidenced | generated test table, scripts | docs/evidence | — | — |

## Deliverables

| Deliverable | Status | Location |
|---|---|---|
| Technical report (Harvard) | Complete draft; student must add name/ID, review and rewrite in own words | `docs/report/` |
| Code repository | Complete | repository root |
| 10-minute presentation + live demo | Slides and runbook complete; rehearsal by student | `docs/presentation/` |
