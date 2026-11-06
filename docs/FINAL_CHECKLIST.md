# Final assessment checklist (Stage 14)

Audit against the original brief (`docs/brief/L6-Intelligent_Systems_Assessment_Project_Brief.pdf`) and the 80–100 % rubric band, 6 November 2026. Detailed per-requirement mapping: `docs/requirements_traceability.md`.

## A. Brief rules (system requirements)

| # | Brief rule | Status | Evidence location | Testing status | Outstanding |
|---|---|---|---|---|---|
| 1 | Low/Medium/High risk from conditions and history | ✅ Done | `shared/smartvitals_core/risk.py`; report §10.3 | TC-U11, TC-I02 pass | — |
| 2 | Continuous IoT-style ingestion (simulated) | ✅ Done | `simulator/`, `backend/app/services/ingestion.py`; screenshot C1 | e2e 8/8; TC-I05, TC-R06 | — |
| 3 | ML classifies Normal/Warning/Critical | ✅ Done | `ml/`, `backend/app/ml_runtime/`; report §12–13 | TC-M01–M06 | — |
| 4 | Critical → automatic alert with patient ID, vitals, timestamp to assigned clinician | ✅ Done | `services/alerts.py`; screenshots B1, F2 | TC-I07, TC-I08, e2e | — |
| 5 | Secure, access-controlled; clinicians only own patients; patient view only own data | ✅ Done | `api/deps.py`; screenshots E2, E3 | TC-S01–S14 | — |
| 6 | Historical record of readings and alerts per patient | ✅ Done | DB schema (report §10); patient detail | TC-I17 | — |
| 7 | UK GDPR regard; no real data | ✅ Done | report §18; synthetic generator; audit log | — | DPIA/retention only proposed |
| 8 | Trend visualisation | ✅ Done | `dashboard/components/charts.py`; screenshots B1, E1, E3 | screenshots | — |
| 9 | Missing/delayed/anomalous data handled without false or missing alerts | ✅ Done | `quality.py`, `ingestion.py`, edge gateway; report §13.6–13.7, §16.4 | TC-I10–I14, TC-R05–R09, TC-M05/M06, e2e | Flatline detection 56 % (documented) |
| 10 | Admin/clinician per-patient thresholds | ✅ Done | `views/configuration.py`, `services/thresholds.py`; screenshot E1_config | TC-I18, TC-I19 | — |
| 11 | Emerging-technology architecture, justified | ✅ Done | hybrid edge/cloud, REST API, modular services, Docker; report §7.2, §9 | e2e outage test | Docker image build to verify on own machine |

## B. Required outputs

| # | Output | Status | Location | Outstanding |
|---|---|---|---|---|
| 1 | Critically evaluate ≥ 2 approaches [LO1] | ✅ | Report §7.1 (ML models), §7.2 (edge vs cloud); `docs/stage-1-2/02_…` | — |
| 2 | Working IPMS: ingestion + trained ML + dashboard, appropriate architecture [LO2] | ✅ | Repository; report §9–15 | Build Docker images once on presentation laptop |
| 3 | Ethical, security, privacy, sustainability, societal assessment [LO3] | ✅ | Report §17–19 | — |
| 4 | Thorough testing incl. ML metrics, screenshots, test cases | ✅ | `docs/evidence/` (72/72 tests, 24 screenshots, e2e 8/8); report §13, §16 | — |
| 5 | Professional report, Harvard referencing [LO3/LO4] | ✅ draft | `docs/report/Smart_Vitals_Technical_Report.docx/.pdf/.md` | **Student: add name/ID, confirm word count with tutor, review and rewrite in own words, check every reference against its source** |
| 6 | 10-minute presentation + demo [LO4] | ✅ prepared | `docs/presentation/` (14 slides with notes, runbook) | **Student: rehearse at least 3 times; dry-run the live demo on the presentation machine** |

## C. 80–100 % rubric band

| Criterion | Evidence | Self-assessment |
|---|---|---|
| Fully functional, all features, robust missing/anomalous data, correct alerts | Traceability matrix (all FR evidenced), e2e 8/8, alert replay 20/20 with 0 alerts on faulty data | Met (synthetic setting) |
| Well-evaluated ML: metrics, selection, limitations | 4 models + baseline; patient split; CV; subgroups; robustness; alert-level replay; honest shortfall (test Critical recall 0.926) | Met |
| Excellent, justified architecture with emerging technology | Hybrid edge/cloud with store-and-forward and offline local alerts; REST; Docker; shared core; trade-off observed live | Met (MQTT not implemented) |
| Comprehensive, critical ethics/security/privacy/sustainability | Report §17–19 incl. residual vulnerabilities and untested bias | Met |
| Additional features beyond requirements | Explainable predictions; Isolation Forest anomaly flag; edge offline alerts; technical vs clinical alerts; alert lifecycle with notes and escalation; patient portal; audit-log viewer; account lockout; alert-level evaluation; simulator control panel; CSV export | Met |
| Professional report with Harvard references | 38-page report, 32 Harvard references; 9 web-verified this session (dates, volumes, DOIs), the rest are standard texts and papers whose details the student should confirm (`docs/report/references.md`) | Met pending student review |
| Confident presentation | Slides, notes, runbook, prepared Q&A | Depends on rehearsal |
| Well-organised, optimised, tested code | Modular packages, pinned deps, 87 % coverage, window-function queries, smaller and faster model chosen | Met |

## D. Genuine external blockers encountered

1. **Container registries blocked** in the development sandbox (Docker Hub, ECR, GCR, Quay all returned 403), so the images could not be built there. Mitigation: Compose file validated with `docker compose config`; whole stack run natively on PostgreSQL 16 for all evidence. **Action: run `docker compose up --build` on your machine.**
2. **Swagger UI CDN blocked** in the sandbox, so there is no `/docs` screenshot. The API works; check `/docs` on your machine.

## E. Outstanding work for the student (cannot be done on your behalf)

- [ ] Confirm with Dr Abdullah: word count, submission format for the code, AI-use policy (Stage 1 questions Q1–Q8).
- [ ] Declare AI assistance as required (report Appendix G; `docs/progress_log.md`).
- [ ] Read and understand all code; be ready to explain any part in the demo Q&A.
- [ ] Revise the report in your own words; add name and student ID on the title page; update the Word table of contents (right-click → Update field).
- [ ] Build and run with Docker on the presentation laptop; capture a screenshot of `docker compose ps` and `/docs` for the appendix if wanted.
- [ ] Rehearse the 10-minute talk and the live demo; keep the screenshot fallback ready.
