# Smart Vitals — Intelligent Patient Monitoring System

CMS22301 Intelligent Systems and Emerging Technologies · Ravensbourne University London · Deadline 11 Dec 2026, 16:00

> **Educational prototype.** Smart Vitals uses **synthetic data only**, is **not a medical device** and is **not clinically validated**. All patients are invented identities.

Simulated wearables stream heart rate, SpO₂, blood pressure, temperature and (for diabetic patients) glucose through an **edge gateway** with a store-and-forward buffer into a **FastAPI** backend on **PostgreSQL**. A **data-quality layer** separates sensor faults from deterioration. A **gradient-boosting model**, backed by patient-specific thresholds and hard safety limits, classifies each reading as Normal, Warning or Critical. **De-duplicated, explainable alerts** go to the assigned clinician on a role-secured **Streamlit** dashboard with live trends.

## Key results (all from synthetic data — see the report)

| | |
|---|---|
| Model (12 unseen test patients) | accuracy 0.981 · macro-F1 0.936 · Critical precision 0.936 / recall 0.926 (rule baseline: macro-F1 0.573, Critical recall 0.342) |
| Alert-level replay | 20/20 Critical episodes detected · median delay 0 min · 0.83 false alerts per patient-day · 0 alerts on faulty data |
| Tests | **72/72 pass** on PostgreSQL 16 (also on SQLite) · 87 % coverage |
| Live end-to-end demo | **8/8** scripted checks pass (Critical alert, artefact, dropout, outage/replay, duplicates, disconnection, hypertensive crisis) |

## Where everything is

| Deliverable | Location |
|---|---|
| Technical report | `docs/report/Smart_Vitals_Technical_Report.docx` (+ `.pdf`, Markdown source `.md`) |
| Presentation + demo runbook | `docs/presentation/Smart_Vitals_Presentation.pptx`, `docs/presentation/demo_script.md` |
| Final requirements checklist | `docs/FINAL_CHECKLIST.md` |
| Requirements traceability | `docs/requirements_traceability.md` |
| Progress and AI-assistance log | `docs/progress_log.md` |
| Diagrams (architecture, data flow, ERD, ML, alerts) | `docs/diagrams/*.png` (Mermaid sources `*.mmd`) |
| Test evidence | `docs/evidence/test-results/` (generated `test_cases.md`, `junit.xml`, coverage, e2e JSON, demo log) |
| Screenshots (genuine, live system) | `docs/evidence/screenshots/` |
| ML evaluation | `ml/reports/` (also copied to `docs/evidence/ml-results/`) |
| Trained model | `ml/models/smartvitals_classifier.joblib`, `isolation_forest.joblib`, `model_metadata.json` |
| Stage 1–2 analysis | `docs/stage-1-2/` |
| Brief and handout | `docs/brief/` |

## Quick start (one command)

```bash
./start.sh            # installs everything and starts the whole system, opens the dashboard
./start.sh stop       # stop it   (also: ./start.sh status, ./start.sh logs)
```

It tries Docker first and falls back automatically to a local Python setup (PostgreSQL, or a SQLite file if PostgreSQL is unavailable), installs missing Python/packages, checks the ML model (retrains it if it cannot be loaded) and picks free ports. Options: `--native`, `--sqlite`, `--scenario normal|demo|stress`, `--reset`, `--no-backfill`, `--retrain`. Logs: `.run/`.

## Run with Docker (recommended)

Requires Docker Desktop.

```bash
cp .env.example .env          # then edit the secrets (JWT_SECRET, DEVICE_KEY_SECRET, POSTGRES_PASSWORD)
docker compose up --build     # db, api, simulator, dashboard
```

- Dashboard: http://localhost:8501
- API docs (Swagger): http://localhost:8000/docs
- Simulator control API (demo tool): http://localhost:8100/status

Optional synthetic history for richer trend charts:
`docker compose exec api python /srv/scripts/backfill_history.py --hours 3`

> **Verify before the presentation.** The development sandbox could not reach Docker registries, so the images were **not built there**. `docker compose config` was validated, and the whole stack was run and tested natively against PostgreSQL 16. Run `docker compose up --build` once on your own machine and check the dashboard before the demo.

## Run without Docker

Requires Python 3.13 (3.11+ should work, but the saved model was trained with scikit-learn 1.9.1, so keep that version) and PostgreSQL 16.

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt                   # includes the shared core package (-e shared)
createdb smartvitals                                  # or create user/database smartvitals/smartvitals
export DATABASE_URL=postgresql+psycopg://smartvitals:smartvitals@localhost:5432/smartvitals
python scripts/reset_db.py --yes                      # creates tables + synthetic seed data
python scripts/backfill_history.py --hours 3          # optional history
bash scripts/run_local.sh demo                        # API :8000, simulator :8100, dashboard :8501
```

## Demo accounts (synthetic environment only — change via `.env`)

| Role | Username | Password |
|---|---|---|
| Administrator | `admin` | `Admin#2026` |
| Clinicians | `dr.patel`, `dr.okafor`, `dr.chen` | `Clinician#2026` |
| Patient portal (SV-0001) | `patient.sv0001` | `Patient#2026` |

## Simulator scenarios

`SCENARIO=normal` (stable patients, rare random faults), `demo` (scripted: Warning episode, acute Critical, artefact, dropout, network outage, retransmission, device off, hypertensive crisis over about 4 minutes) or `stress` (frequent random episodes and faults). Events can also be triggered live from the dashboard's **Simulator control** page. See `docs/presentation/demo_script.md`.

## Tests and evidence

```bash
pytest                                   # 76 tests; uses TEST_DATABASE_URL or the local smartvitals_test DB, else SQLite
python scripts/generate_test_report.py   # re-runs tests and regenerates docs/evidence/test-results/
python scripts/verify_demo.py            # after a 'demo' scenario run: end-to-end checks via the API
python scripts/capture_screenshots.py --prefix X --user admin --shots overview,alerts,patient:SV-0002   # needs Playwright
```

## Retrain the model

```bash
python ml/training/train.py              # ≈ 7 min on 2 CPU cores; writes ml/models and ml/reports
python ml/training/evaluate_alerting.py  # alert-level replay of the test patients
```

## Repository layout

```
shared/smartvitals_core/  domain logic shared by training, backend and simulator
backend/app/              FastAPI: core (config, security), db, models, schemas, api/v1, services, ml_runtime
ml/                       training scripts, saved models, reports (data/ is regenerable)
simulator/                wearables, edge gateway (SQLite buffer), scenarios, control API
dashboard/                Streamlit app: views/ (8 pages), components/
tests/                    unit, integration, security, reliability, ml
scripts/                  reset_db, backfill_history, run_local.sh, capture_screenshots, verify_demo, generate_test_report
docs/                     brief, stage-1-2, diagrams, report, presentation, evidence, checklist, logs
```

## Academic integrity

This project was developed with substantial AI assistance (see `docs/progress_log.md` and report Appendix G). Confirm the module's AI-use policy with the tutor, declare the assistance as required, and make sure you understand, and can explain, every component before submitting or presenting.
