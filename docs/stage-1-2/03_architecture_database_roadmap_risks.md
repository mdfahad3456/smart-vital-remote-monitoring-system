# Smart Vitals — Proposed Architecture, Database, Project Structure, Roadmap and Risks

Status: DRAFT for approval. Diagrams are written in Mermaid (they render on GitHub and in VS Code with a Mermaid extension). They are *proposals*; final versions in `docs/diagrams/` will be updated to match what is actually built.

---

> **Outcome (added 6 Nov 2026):** implemented as designed, with these changes: a shared `shared/smartvitals_core` package; tables `patient_alert_state` added and `alerts.reason_code` used for technical alerts; `create_all` used at start-up instead of Alembic migrations; dashboard pages live in `dashboard/views/`. Final diagrams that match the code: `docs/diagrams/*.png`.


## 1. Proposed system architecture

### 1.1 High-level architecture (modular services, hybrid edge/cloud)

```mermaid
flowchart LR
  subgraph EDGE["Edge tier — simulated patient home"]
    S1[Wearable sensor simulators<br/>HR · SpO2 · BP · Temp · Glucose]
    GW[Edge gateway<br/>validation · artefact detection<br/>dedup · heartbeat<br/>store-and-forward buffer]
    S1 --> GW
  end

  subgraph CLOUD["Cloud tier — Docker Compose"]
    ING[Ingestion API<br/>FastAPI /ingest]
    QUAL[Data-quality service]
    MLS[ML inference service<br/>feature windows · model · fallback]
    ALS[Alert service<br/>dedup · escalation · lifecycle]
    API[Core REST API<br/>auth · RBAC · patients · history · config]
    DB[(PostgreSQL)]
    ING --> QUAL --> MLS --> ALS
    ING --> DB
    MLS --> DB
    ALS --> DB
    API <--> DB
  end

  subgraph UI["Presentation"]
    DASH[Clinician / Admin dashboard<br/>Streamlit + Plotly]
  end

  GW -- HTTPS + device key<br/>(optional MQTT) --> ING
  DASH -- HTTPS + JWT --> API
```

The backend is a **modular monolith**: one FastAPI codebase with clearly separated modules (ingestion, quality, ML, alerts, auth, patients), deployed as one container. Simulator/gateway, database and dashboard are separate containers. This keeps the benefits of service boundaries (independent responsibilities, testability, could later be split into microservices) without the operational overhead of many services in a prototype. The report will justify this against a full microservices design (Kleppmann, 2017; Tanenbaum and Van Steen, 2007).

### 1.2 Data flow for one reading

```mermaid
sequenceDiagram
  participant Sen as Sensor sim
  participant GW as Edge gateway
  participant ING as Ingestion API
  participant Q as Data quality
  participant ML as ML service
  participant AL as Alert service
  participant DB as PostgreSQL
  participant D as Dashboard

  Sen->>GW: raw reading (patient_id, device_id, seq, ts, values)
  GW->>GW: range check, flatline/artefact check, dedup by seq
  alt network down
    GW->>GW: buffer locally, retry with backoff
  end
  GW->>ING: POST /api/v1/ingest/readings (batch, device key)
  ING->>DB: insert reading (idempotent on device_id+seq)
  ING->>Q: assess quality (VALID / MISSING / INVALID / ARTEFACT / LATE)
  alt not VALID
    Q->>DB: store quality flag, no clinical classification
    Q->>AL: sustained loss? → TECHNICAL alert
  else VALID
    Q->>ML: build window features, predict
    ML->>DB: store prediction (class, probabilities, model version, explanation)
    ML->>AL: Warning / Critical?
    AL->>DB: create or update alert (dedup, escalation)
  end
  D->>DB: (via API) poll every few seconds → refresh views
```

### 1.3 Reading-quality decision (sensor failure vs deterioration)

| Condition detected | Quality status | Classified by ML? | Alert |
|---|---|---|---|
| All required fields present, physiologically plausible | VALID | Yes | Clinical (if Warning/Critical) |
| Field missing / null | MISSING | No (for that vital) | None; TECHNICAL after sustained loss |
| Impossible value (e.g. SpO2 > 100, HR = 0 with others normal, temp < 25 °C) | INVALID | No | None; logged |
| Flatline (identical values for N readings) or sudden isolated spike not corroborated by other vitals | SUSPECT_ARTEFACT | Recorded, not alerted until corroborated | None or TECHNICAL |
| Device timestamp older than tolerance | LATE | Yes, but alert marked "delayed data" | Clinical, flagged as late |
| No heartbeat for > timeout | DISCONNECTED (device status) | — | TECHNICAL |

Key rule: **missing or faulty data is never classified as Critical** (FR-ER-01). A real deterioration usually moves several vitals together (e.g. HR up as SpO2 falls); an artefact usually affects one channel abruptly. That corroboration logic is how the system tells them apart, and it is tested explicitly.

### 1.4 ML workflow

```mermaid
flowchart TD
  G[Synthetic cohort generator<br/>latent state → noisy readings + faults] --> R[Raw dataset CSV/Parquet<br/>labelled SYNTHETIC]
  R --> P[Preprocessing<br/>drop fault rows · type checks · ordering]
  P --> F[Feature engineering<br/>rolling mean/std · slope · delta from baseline · context]
  F --> SPL[Split by patient<br/>train / validation / test]
  SPL --> T[Train candidates<br/>Rules · LR · DT · RF · HGB · IsolationForest]
  T --> V[Tune on validation folds]
  V --> E[Evaluate on test patients<br/>accuracy · P/R/F1 · confusion matrix · PR curves · latency]
  E --> S[Select model by pre-set criteria]
  S --> SAVE[Save model + metadata<br/>version · features · metrics · seed]
  SAVE --> INT[Load in backend ML service]
```

### 1.5 Alert-generation workflow

```mermaid
flowchart TD
  A[Prediction for a VALID reading] --> B{Class?}
  B -- Normal --> N[No alert<br/>auto-resolve open Warning after N normal readings?<br/>(clinician-only resolution by default)]
  B -- Warning --> W{Open alert for patient?}
  B -- Critical --> C{Persistence met?<br/>≥2 consecutive Critical<br/>OR hard safety limit breached}
  C -- No --> W
  C -- Yes --> CO{Open Critical alert exists?}
  CO -- Yes --> U1[Update: last_seen, occurrence_count, latest vitals]
  CO -- No --> OW{Open Warning exists?}
  OW -- Yes --> ESC[Escalate Warning → Critical<br/>record alert_event]
  OW -- No --> NEW[Create Critical alert<br/>patient, vitals, ts, clinician]
  W -- Open Warning/Critical --> U2[Update existing, no new alert]
  W -- None, outside cooldown --> NEWW[Create Warning alert]
  NEW --> DSP[Dashboard banner + alerts list]
  ESC --> DSP
  NEWW --> DSP
  DSP --> ACK[Clinician acknowledges → resolves, with note<br/>audit logged]
```

### 1.6 Proposed REST API (v1)

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/api/v1/auth/login` | public | Exchange credentials for JWT |
| GET | `/api/v1/auth/me` | any | Current user |
| GET | `/api/v1/health` | public | Liveness/readiness (db + model loaded) |
| GET/POST | `/api/v1/patients` | admin (all) / clinician (own only, read) | List / create patients |
| GET/PATCH | `/api/v1/patients/{id}` | admin / assigned clinician | Profile, update |
| PUT | `/api/v1/patients/{id}/assignment` | admin | Assign clinician |
| GET | `/api/v1/patients/{id}/readings?from&to&vital` | admin / assigned clinician | History for charts |
| GET | `/api/v1/patients/{id}/latest` | admin / assigned clinician | Current vitals + classification + device status |
| GET/PUT | `/api/v1/patients/{id}/thresholds` | admin / assigned clinician | Per-patient thresholds |
| GET/PUT | `/api/v1/patients/{id}/monitoring-config` | admin / assigned clinician | Sensor interval, enabled vitals |
| POST | `/api/v1/ingest/readings` | device key | Batch ingestion from gateway (idempotent) |
| POST | `/api/v1/ingest/heartbeat` | device key | Device liveness |
| GET | `/api/v1/alerts?status&severity&patient_id` | admin / clinician (own patients) | Alert list/history |
| POST | `/api/v1/alerts/{id}/acknowledge` · `/resolve` | assigned clinician / admin | Lifecycle actions |
| GET | `/api/v1/dashboard/summary` | admin / clinician | Overview counts (scoped to user) |
| GET/POST/PATCH | `/api/v1/clinicians` | admin | Clinician management |
| GET | `/api/v1/audit-logs` | admin | Audit trail |
| GET | `/api/v1/model/info` | admin | Active model version and metrics |

Object-level authorisation (does *this* clinician own *this* patient?) is enforced in one reusable dependency used by every patient-scoped endpoint, addressing OWASP API1:2023 Broken Object Level Authorization.

---

## 2. Proposed database schema (PostgreSQL)

### 2.1 Entity-relationship diagram

```mermaid
erDiagram
  USERS ||--o| CLINICIANS : "is (role=CLINICIAN)"
  CLINICIANS ||--o{ PATIENTS : "assigned to"
  PATIENTS ||--o{ PATIENT_CONDITIONS : has
  CONDITIONS ||--o{ PATIENT_CONDITIONS : "coded as"
  PATIENTS ||--|| MONITORING_CONFIGS : has
  PATIENTS ||--o{ PATIENT_THRESHOLDS : has
  PATIENTS ||--o{ DEVICES : wears
  DEVICES ||--o{ SENSOR_READINGS : produces
  PATIENTS ||--o{ SENSOR_READINGS : "belongs to"
  SENSOR_READINGS ||--o| ML_PREDICTIONS : "classified by"
  MODEL_VERSIONS ||--o{ ML_PREDICTIONS : made
  PATIENTS ||--o{ ALERTS : raises
  CLINICIANS ||--o{ ALERTS : "notified"
  SENSOR_READINGS ||--o{ ALERTS : triggers
  ALERTS ||--o{ ALERT_EVENTS : history
  USERS ||--o{ AUDIT_LOGS : performs
```

### 2.2 Tables

Conventions: UUID primary keys (non-guessable IDs, harder to enumerate), `created_at`/`updated_at` as `timestamptz` (UTC), soft delete via `is_active` where records must be kept for audit.

**users** — `id` PK · `username` UNIQUE NOT NULL · `email` UNIQUE · `password_hash` NOT NULL · `role` CHECK IN ('ADMIN','CLINICIAN','PATIENT') · `is_active` · `last_login_at` · `failed_login_count` · timestamps

**clinicians** — `id` PK · `user_id` FK→users UNIQUE · `full_name` · `specialty` · `contact_extension` · timestamps

**patients** — `id` PK · `mrn` UNIQUE (synthetic "SV-000123") · `synthetic_name` · `date_of_birth` (or `age`) · `sex` · `assigned_clinician_id` FK→clinicians (nullable, ON DELETE SET NULL) · `risk_category` CHECK IN ('LOW','MEDIUM','HIGH') · `risk_score` · `risk_calculated_at` · `prior_admissions_12m` · `history_notes` (synthetic) · `is_active` · `is_synthetic` BOOLEAN DEFAULT TRUE · timestamps

**conditions** — `id` PK · `code` UNIQUE ('HTN','T2DM','T1DM','AF', …) · `name` · `risk_weight`

**patient_conditions** — `patient_id` FK · `condition_id` FK · `diagnosed_on` · PK(`patient_id`,`condition_id`)

**monitoring_configs** — `id` PK · `patient_id` FK UNIQUE · `interval_seconds` CHECK > 0 · `glucose_enabled` · `persistence_count` (Critical confirmations) · `alert_cooldown_minutes` · `heartbeat_timeout_seconds` · `status` ('ACTIVE','PAUSED') · timestamps

**patient_thresholds** — `id` PK · `patient_id` FK · `vital` CHECK IN ('HR','SPO2','SBP','DBP','TEMP','GLUCOSE') · `warning_low` · `warning_high` · `critical_low` · `critical_high` · `set_by_user_id` FK→users · `reason` · timestamps · UNIQUE(`patient_id`,`vital`) · CHECK `critical_low ≤ warning_low ≤ warning_high ≤ critical_high`

**devices** — `id` PK · `patient_id` FK · `device_type` · `api_key_hash` · `last_seen_at` · `battery_pct` · `status` ('ONLINE','OFFLINE','FAULT') · timestamps

**sensor_readings** — `id` BIGSERIAL PK · `patient_id` FK NOT NULL · `device_id` FK · `sequence_no` · `measured_at` timestamptz NOT NULL (device time) · `received_at` timestamptz DEFAULT now() · `heart_rate` · `spo2` · `systolic_bp` · `diastolic_bp` · `temperature_c` · `glucose_mg_dl` (nullable) · `quality_status` CHECK IN ('VALID','MISSING','INVALID','SUSPECT_ARTEFACT','LATE') · `quality_detail` JSONB · `is_synthetic` · UNIQUE(`device_id`,`sequence_no`) for idempotency · INDEX(`patient_id`,`measured_at` DESC) · plausibility CHECKs on each vital (wide physical bounds)

**model_versions** — `id` PK · `name` · `algorithm` · `version` · `artefact_path` · `feature_list` JSONB · `metrics` JSONB · `trained_at` · `is_active`

**ml_predictions** — `id` PK · `reading_id` FK UNIQUE · `model_version_id` FK · `predicted_class` CHECK IN ('NORMAL','WARNING','CRITICAL') · `probabilities` JSONB · `anomaly_score` · `explanation` JSONB · `is_fallback` BOOLEAN · `created_at`

**alerts** — `id` PK · `patient_id` FK · `clinician_id` FK (assigned at time of alert) · `trigger_reading_id` FK · `alert_type` CHECK IN ('CLINICAL','TECHNICAL') · `severity` CHECK IN ('WARNING','CRITICAL') · `status` CHECK IN ('OPEN','ACKNOWLEDGED','RESOLVED') · `vitals_snapshot` JSONB · `message` · `first_seen_at` · `last_seen_at` · `occurrence_count` · `acknowledged_by`/`acknowledged_at` · `resolved_by`/`resolved_at` · `resolution_note` · partial UNIQUE index on (`patient_id`,`alert_type`) WHERE `status` <> 'RESOLVED' (enforces de-duplication in the database itself)

**alert_events** — `id` PK · `alert_id` FK · `event_type` ('CREATED','UPDATED','ESCALATED','ACKNOWLEDGED','RESOLVED') · `actor_user_id` · `details` JSONB · `created_at`

**audit_logs** — `id` PK · `user_id` FK (nullable for device/system) · `action` · `resource_type` · `resource_id` · `ip_address` · `outcome` ('SUCCESS','DENIED','ERROR') · `details` JSONB · `created_at` (append-only)

### 2.3 Patient risk-category rule (proposal)

`risk_score = Σ condition.risk_weight + age_points + history_points`

- Condition weights: hypertension 1, type 2 diabetes 1, type 1 diabetes 2, cardiac arrhythmia (e.g. AF) 2; +1 if ≥ 2 conditions (multimorbidity)
- Age: < 50 → 0; 50–69 → 1; ≥ 70 → 2
- History: prior admissions in last 12 months: 0 → 0; 1 → 1; ≥ 2 → 2
- Category: 0–2 Low · 3–4 Medium · ≥ 5 High

This rule is an **assumption**, documented and not clinically validated (Assumption A5). Risk category is also used to set default persistence and cooldown (e.g. High-risk patients alert after one confirmed Critical).

---

## 3. Project folder structure

The skeleton below has been created in this folder (each directory contains a README explaining what goes there). Code files are added from Stage 4 onward.

```
fahad/
├── README.md                     Project overview, status, how to run (completed in Stage 4)
├── .gitignore
├── docker-compose.yml            (Stage 4)
├── .env.example                  (Stage 4) — no secrets committed
├── docs/
│   ├── brief/                    Original assessment brief and module handout (PDFs)
│   ├── stage-1-2/                Requirements, research, architecture proposal (this document)
│   ├── diagrams/                 Final architecture, data-flow, ERD, ML, alert diagrams
│   ├── report/                   Technical report drafts, references.md (Harvard)
│   ├── presentation/             Slides, demo script, rehearsal notes
│   ├── evidence/
│   │   ├── screenshots/          Genuine screenshots, named by test ID and date
│   │   ├── test-results/         pytest output, coverage, Postman runs
│   │   └── ml-results/           Metrics JSON, confusion matrices, PR curves
│   ├── requirements_traceability.md
│   └── progress_log.md           Dated log of work done and AI-assistance record
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic/                  Database migrations
│   └── app/
│       ├── main.py
│       ├── core/                 config, security (JWT, Argon2), logging, errors
│       ├── db/                   session, base, seed data
│       ├── models/               SQLAlchemy ORM models
│       ├── schemas/              Pydantic request/response models
│       ├── api/v1/               routers: auth, patients, ingest, alerts, config, admin
│       ├── services/             risk scoring, data quality, ML inference, alerting, audit
│       └── ml_runtime/           model loading, feature windows, fallback rules
├── ml/
│   ├── generator/                Shared synthetic cohort + reading generator
│   ├── data/                     raw/ and processed/ (git-ignored, regenerable)
│   ├── notebooks/                Exploration and figures
│   ├── training/                 train.py, evaluate.py, compare.py
│   ├── models/                   Saved model artefacts + metadata
│   └── reports/                  Generated metrics and plots
├── simulator/
│   ├── Dockerfile
│   ├── sensors/                  Per-vital sensor simulators
│   ├── gateway/                  Edge gateway: validation, dedup, buffer, heartbeat
│   └── scenarios/                Demo scenarios (normal, warning, critical, faults, outage)
├── dashboard/
│   ├── Dockerfile
│   ├── app.py
│   ├── pages/                    Overview, Patients, Patient detail, Alerts, Configuration
│   └── components/               API client, charts, status badges
├── tests/
│   ├── unit/                     risk scoring, quality rules, features, alert logic
│   ├── integration/              API + DB, ingestion → prediction → alert pipeline
│   ├── security/                 auth, RBAC, object-level access
│   ├── ml/                       model loading, prediction contract, metric thresholds
│   └── postman/                  Postman collection + environment
└── scripts/                      seed_db, run_demo, export_evidence helpers
```

---

## 4. Development roadmap (6 Nov → 11 Dec 2026, ≈ 5 weeks)

Aim to **submit by Thursday 10 December**, keeping the final day as a buffer.

| Week | Dates | Stages | Deliverables / exit criteria |
|---|---|---|---|
| 0 | Fri 6 – Sun 8 Nov | 1–2 (this pack), approval | Decisions D1–D5 made; tutor questions Q1–Q8 sent |
| 1 | Mon 9 – Sun 15 Nov | 3 Design · 4 Setup · 5 Backend (part) | Final diagrams; Docker Compose with Postgres + API running; migrations; auth + RBAC; patients/clinicians CRUD; seed data; first unit tests |
| 2 | Mon 16 – Sun 22 Nov | 5 Backend (rest) · 6 ML · 7 Simulator | Generator library; training dataset; all candidate models trained and compared; model saved; ingestion endpoint; edge gateway with buffering; simulator streaming ≥ 10 patients |
| 3 | Mon 23 – Sun 29 Nov | 8 Alerts · 9 Dashboard | Data-quality layer; ML integrated with fallback; alert dedup/escalation/lifecycle; dashboard: overview, patients, detail charts, alerts, configuration; live refresh. *(Optional MQTT here if on schedule)* |
| 4 | Mon 30 Nov – Sun 6 Dec | 10 Security/reliability · 11 Testing · 12 Report (bulk) | Full test-case table executed with genuine results; coverage report; screenshots; ML evaluation figures; additional features; report sections 1–20 drafted (report writing starts in Week 2 in parallel) |
| 5 | Mon 7 – Fri 11 Dec | 12 Report final · 13 Presentation · 14 Verification | References checked; final traceability checklist; slides; demo script rehearsed ≥ 3 times with a backup recording; **submit by 10 Dec** |

Report-writing runs in parallel from Week 2: literature review and technology comparison (sections 6–7) can be written from this Stage 2 pack while code is being built.

---

## 5. Risks, assumptions and mitigations

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | **Circular ML**: if labels are thresholds on the same readings, the model just re-learns the rules and scores near 100 %, which a marker will see through | High | High | Labels from latent simulator state (A4); realistic noise and artefacts; compare against the rule baseline; evaluate on unseen patients and unseen scenarios; discuss honestly as a limitation |
| R2 | Synthetic data does not reflect real physiology, so results do not transfer | Certain | Medium | State clearly; base generator ranges on published norms; propose open-dataset validation as future work |
| R3 | Scope creep from additional features delays core features | Medium | High | Core (Must) items first; additional features only after Week 3 exit criteria are met |
| R4 | Time: 5 weeks for system + report + presentation | High | High | Roadmap with weekly exit criteria; report in parallel; buffer day |
| R5 | Live demo failure (Docker, network, laptop) | Medium | High | Scripted demo scenarios; pre-pulled images; local fallback run without Docker; backup screen recording |
| R6 | Alarm fatigue vs missed alerts trade-off poorly tuned | Medium | Medium | Persistence + hard-limit bypass; measure false-alert rate and missed-Critical rate on test scenarios |
| R7 | Access-control bug exposes another clinician's patient | Low | High | Single object-level auth dependency; dedicated security tests for every patient-scoped endpoint |
| R8 | Fabricated or non-genuine evidence (screenshots/metrics) | — | Critical (misconduct) | All evidence generated from actual runs, timestamped, scripts committed |
| R9 | Academic-integrity concerns over AI assistance | Medium | Critical | Confirm policy with tutor (Q7); keep `progress_log.md`; be able to explain every component |
| R10 | Invented or inaccurate references | Medium | High | Every reference verified against the original source before inclusion; `references.md` tracks verification status |
| R11 | Streamlit limits on bespoke UI or real-time push | Low | Low | Polling refresh is sufficient for outpatient monitoring; React noted as future work |

Assumptions are listed in `01_assessment_understanding_and_requirements.md` §5. Questions for the tutor are in §6 of that document.
