# Smart Vitals — Stage 1: Assessment Understanding and Requirements Analysis

| | |
|---|---|
| Module | CMS22301 Intelligent Systems and Emerging Technologies (Level 6, 40 credits) |
| Tutor | Dr Saima Abdullah |
| Deadline | Friday 11 December 2026, 16:00 (Canvas: report + code repository; live presentation/demo) |
| Sources analysed | `docs/brief/L6-Intelligent_Systems_Assessment_Project_Brief.pdf`, `docs/brief/CMS22301_Project_Ideas_Ten_Intelligent_Systems.pdf`, project master instruction |
| Status | DRAFT — awaiting review and approval before implementation |

---

## 1. Understanding of the assessment

MedLink Community Health Trust wants to pilot remote monitoring for outpatients with hypertension, diabetes and cardiac arrhythmia. The assessment asks for a **working prototype Intelligent Patient Monitoring System (IPMS)** that:

1. **Collects** five vital signs from simulated wearable/IoT sensors (heart rate, SpO2, blood pressure, temperature, and glucose for diabetic patients only).
2. **Classifies** each reading or sequence of readings as **Normal / Warning / Critical** using a trained and evaluated ML model.
3. **Alerts** the assigned clinician automatically on Critical (and supports Warning), with patient ID, vitals and timestamp.
4. **Presents** everything in a clinician dashboard with history and trend charts, and per-patient threshold configuration.
5. **Protects** the data: authentication, role-based access, clinicians see only their own patients, UK GDPR principles, synthetic data only.
6. **Survives** imperfect data: missing, delayed, invalid or duplicate readings and sensor dropouts, *without generating false alerts or missing real ones*.
7. **Reflects emerging-technology principles** (edge/cloud split, APIs, microservices/containers), with every design choice justified.

The marks are not only for the software. The brief's six required outputs map to the learning outcomes:

| Brief output | What it demands | LO |
|---|---|---|
| 1 | Critical evaluation of ≥2 technology approaches (e.g. ML model types; edge vs cloud) with justification | LO1 |
| 2 | Working IPMS: IoT ingestion + trained/evaluated ML + clinician dashboard, appropriate architecture | LO2 |
| 3 | Critical assessment of ethical, security, privacy, sustainability and societal implications, and how the design addresses them | LO3 |
| 4 | Thorough testing incl. ML metrics (accuracy, precision, recall, F1, confusion matrix), evidenced with screenshots and test cases | LO2/LO3 |
| 5 | Professional technical report, Harvard referencing, design/data/model decisions, assumptions, testing, limitations | LO3/LO4 |
| 6 | 10-minute presentation and live demonstration | LO4 |

**What separates 80–100% from 70–80%** (from the rubric): *all* required features (not "most"), *robust* handling of missing/anomalous data, *correctly triggered* alerts, *thorough* ML evaluation with model-selection discussion, *excellent and well-justified* architecture, *comprehensive and critical* ethics discussion, **additional features showing independent research**, excellent Harvard references, a confident demo, and well-organised, optimised, tested code.

Two points from the brief that are easy to miss:

- Rule 9 says missing/delayed/anomalous readings must be handled "**without generating false or missing alerts**". That is a two-sided requirement: sensor faults must not raise clinical alerts, and a fault must not hide a real deterioration silently. The design therefore needs a separate *technical* alert path for prolonged sensor loss.
- Rule 5 makes a patient-facing view **optional** ("if implemented"). If one is built, it must show only that patient's own data.

The module handout also states a design principle used across the module: every intelligent system has five layers (input, data pipeline, model, decision/action, interface), and the model should **always be compared with a simple baseline**. The design below adopts both.

---

## 2. Functional requirements checklist

Priority: **M** = Must (brief requirement), **S** = Should (needed for 80–100% band), **C** = Could (additional feature, if time allows).
Source: **B** = assessment brief (rule/output number), **MI** = master instruction section.

### 2.1 Patient management

| ID | Requirement | Priority | Source |
|---|---|---|---|
| FR-PM-01 | Each patient has a unique ID, synthetic name, age, chronic condition(s), assigned clinician, risk category and monitoring configuration | M | MI 2.1 |
| FR-PM-02 | Risk category Low / Medium / High derived from chronic conditions and synthetic clinical history | M | B rule 1 |
| FR-PM-03 | Risk category is calculated by a documented, reproducible scoring rule (not hand-assigned) and can be recalculated when data changes | S | MI 2.1 |
| FR-PM-04 | Realistic synthetic patient records seeded for demonstration (no real people) | M | B rule 7, MI 2.1 |
| FR-PM-05 | Administrator can create, edit, deactivate patients and (re)assign clinicians | M | MI 2.6, 7 |
| FR-PM-06 | Glucose monitoring enabled only for patients with diabetes | M | B (vitals list) |

### 2.2 IoT sensor data collection

| ID | Requirement | Priority | Source |
|---|---|---|---|
| FR-IOT-01 | Simulated readings for HR, SpO2, systolic/diastolic BP, temperature, glucose (diabetic only) | M | B rule 2 |
| FR-IOT-02 | Every reading carries patient ID, device/sensor ID and a device timestamp | M | MI 2.2 |
| FR-IOT-03 | Continuous streaming for multiple patients simultaneously | M | B rule 2 |
| FR-IOT-04 | Configurable sensor interval per patient/sensor | M | MI 2.2 |
| FR-IOT-05 | Scenario control: stable, gradual deterioration, acute event, recovery | M | MI 7 Stage 7 |
| FR-IOT-06 | Fault injection: missing values, delayed/late readings, out-of-range values, flatline, disconnection, duplicates, network outage | M | MI 2.2, 2.8 |
| FR-IOT-07 | Edge gateway validates readings and buffers them during network loss (store-and-forward), replaying on reconnect | S | B rule 11, MI 2.8 |
| FR-IOT-08 | Ingestion is idempotent: duplicate readings detected and not stored/classified twice | M | MI 2.8 |
| FR-IOT-09 | Readings classified by data quality (VALID / MISSING / INVALID / SUSPECT_ARTEFACT / LATE) before clinical classification | M | B rule 9, MI 2.2 |

### 2.3 Machine learning

| ID | Requirement | Priority | Source |
|---|---|---|---|
| FR-ML-01 | Model classifies readings/windows as Normal / Warning / Critical | M | B rule 3 |
| FR-ML-02 | At least two candidate approaches compared (planned: Decision Tree, Random Forest, plus Isolation Forest, a gradient-boosting model, and a rule baseline) | M | B output 1, MI 2.3 |
| FR-ML-03 | Synthetic or permitted open/anonymised data; synthetic origin clearly labelled | M | B rule 7, NB 2 |
| FR-ML-04 | Preprocessing, missing-value handling, feature engineering (rolling windows, trends, deltas from patient baseline) | M | MI 2.3 |
| FR-ML-05 | Train/test split that avoids leakage (split by patient, not by row) | M | MI 2.3 |
| FR-ML-06 | Metrics: accuracy, precision, recall, F1 (per class and macro), confusion matrix | M | B output 4 |
| FR-ML-07 | Model selection justified, with Critical-class recall prioritised; limitations documented | M | rubric 80–100 |
| FR-ML-08 | Trained model saved with version metadata and loaded by the backend | M | MI 2.3 |
| FR-ML-09 | Each prediction stored with model version, class probabilities and top contributing features (explainability) | S | MI 8 Ethics |
| FR-ML-10 | Prediction failure falls back safely (rule-based classification flagged as fallback, never silently dropped) | M | MI 2.8 |

### 2.4 Alerts

| ID | Requirement | Priority | Source |
|---|---|---|---|
| FR-AL-01 | Critical classification creates an alert automatically | M | B rule 4 |
| FR-AL-02 | Alert contains patient ID, recorded vitals, timestamp, assigned clinician | M | B rule 4 |
| FR-AL-03 | Alerts stored in the database and shown prominently on the dashboard | M | MI 2.4 |
| FR-AL-04 | Warning alerts supported | M | MI 2.4 |
| FR-AL-05 | Duplicate-alert suppression: one open alert per patient and severity, updated rather than repeated; configurable cooldown | M | MI 2.4 |
| FR-AL-06 | Escalation: an open Warning upgrades to Critical rather than creating a parallel alert | S | MI 2.4 |
| FR-AL-07 | Alert lifecycle: OPEN → ACKNOWLEDGED → RESOLVED, with who/when recorded | S | MI 2.5 |
| FR-AL-08 | Separate *technical* alert type for prolonged sensor loss/fault (never labelled Critical clinical) | M | B rule 9 |
| FR-AL-09 | Persistence rule to cut false alarms (e.g. Critical confirmed on consecutive valid readings), with a hard-limit bypass for extreme values | S | B rule 9 |

### 2.5 Clinician dashboard

| ID | Requirement | Priority | Source |
|---|---|---|---|
| FR-DB-01 | Overview: total patients, Low/Medium/High counts, active Critical alerts, recent activity | M | MI 2.5 |
| FR-DB-02 | Patient list and profile: conditions, clinician, risk category, current vitals, latest ML classification | M | MI 2.5 |
| FR-DB-03 | Patient detail: reading history, trend charts per vital, previous alerts, monitoring/sensor status | M | B rule 8, MI 2.7 |
| FR-DB-04 | Alerts view: Critical and Warning, patient info, timestamp, status, history, acknowledge/resolve | M | MI 2.5 |
| FR-DB-05 | Configuration: per-patient thresholds, monitoring settings, clinician management (admin) | M | B rule 10 |
| FR-DB-06 | Dashboard refreshes automatically as new readings arrive | M | MI 2.5 |
| FR-DB-07 | Visual distinction between "sensor problem" and "clinical deterioration" | S | B rule 9 |
| FR-DB-08 | Explanation panel: why the model classified a reading (contributing vitals/features) | C | additional feature |

### 2.6 Security and access control

| ID | Requirement | Priority | Source |
|---|---|---|---|
| FR-SEC-01 | Authentication (login with username/password, token-based sessions) | M | MI 2.6 |
| FR-SEC-02 | Roles: ADMIN, CLINICIAN (and PATIENT only if the optional patient view is built) | M | MI 2.6 |
| FR-SEC-03 | Passwords hashed with a modern slow hash (Argon2id) | M | MI 2.6 |
| FR-SEC-04 | All API endpoints protected except login and health check | M | MI 2.6 |
| FR-SEC-05 | Clinicians can only read/act on their assigned patients (enforced in the API, not just hidden in the UI) | M | B rule 5 |
| FR-SEC-06 | Sensor/gateway ingestion authenticated with a separate device credential, not a user account | S | MI 2.6 |
| FR-SEC-07 | Audit log of logins, data access, threshold changes and alert actions | S | MI 6 |
| FR-SEC-08 | Patient-facing view (optional) shows only the patient's own data | C | B rule 5 |

### 2.7 Historical data and visualisation

| ID | Requirement | Priority | Source |
|---|---|---|---|
| FR-HD-01 | Store readings, classifications, alerts, timestamps and alert status per patient | M | B rule 6 |
| FR-HD-02 | Trend charts: HR, SpO2, BP, temperature, glucose (where applicable) | M | B rule 8 |
| FR-HD-03 | Time-range filtering (e.g. last hour / 24 h / 7 days) | S | MI 2.7 |
| FR-HD-04 | Charts mark classification and alert points, and show data gaps as gaps (not interpolated) | S | MI 2.7 |

### 2.8 Error handling and reliability

| ID | Requirement | Priority | Source |
|---|---|---|---|
| FR-ER-01 | Missing readings handled; never automatically classified Critical | M | MI 2.8 |
| FR-ER-02 | Delayed readings ordered by device timestamp; late readings flagged | M | MI 2.8 |
| FR-ER-03 | Invalid values (physiologically impossible, wrong type) rejected or flagged with reason | M | MI 2.8 |
| FR-ER-04 | Sensor disconnection detected via heartbeat/staleness timeout | M | MI 2.8 |
| FR-ER-05 | Network interruption: gateway buffers and replays | M | MI 2.8 |
| FR-ER-06 | Duplicate readings ignored idempotently | M | MI 2.8 |
| FR-ER-07 | Database errors handled with retries, transactions and clear API errors (no data corruption) | M | MI 2.8 |
| FR-ER-08 | Model prediction errors handled with safe fallback and logged | M | MI 2.8 |

---

## 3. Non-functional requirements checklist

| ID | Category | Requirement | Measure / evidence |
|---|---|---|---|
| NFR-01 | Performance | Reading-to-dashboard latency suitable for monitoring | Target ≤ 5 s end-to-end at demo load; measured and reported |
| NFR-02 | Performance | ML inference fast enough per reading | Target < 50 ms per prediction on a laptop; measured |
| NFR-03 | Scalability | Supports multiple simultaneous patients | Demo with ≥ 10 patients; load test with ≥ 50 simulated patients |
| NFR-04 | Reliability | No lost readings during short network outages | Store-and-forward test: outage → replay → counts match |
| NFR-05 | Reliability | Graceful degradation if the ML service fails | Fallback test documented |
| NFR-06 | Security | OWASP API Security Top 10 risks considered (esp. broken object-level authorisation) | Security test cases |
| NFR-07 | Privacy | Synthetic data only; data minimisation; retention policy defined | Report section + seed data inspection |
| NFR-08 | Usability | Clinicians find critical information quickly; clear colour + text status (not colour alone) | Dashboard walkthrough; accessibility notes |
| NFR-09 | Maintainability | Modular code, type hints, linting, README, tests | Repo structure, CI-style test run |
| NFR-10 | Portability | Whole system starts with one command | `docker compose up` |
| NFR-11 | Reproducibility | Seeds fixed for data generation and training; model versioned | Re-run produces same metrics |
| NFR-12 | Sustainability | Lightweight models and sensible data retention; resource use measured | Model size, CPU/RAM figures in report |
| NFR-13 | Transparency | Every screen states it is an educational prototype, not a medical device | Footer/banner |
| NFR-14 | Integrity of evidence | All screenshots, test results and metrics are genuine outputs of the built system | Evidence folder with timestamps/logs |

---

## 4. Dependencies

```
Stage 3 design ──► Stage 4 setup ──► Stage 5 backend (auth, patients, ingestion API)
                                        │
             Synthetic data generator ──┼──► Stage 6 ML (needs labelled synthetic data)
                                        │            │
                                        ▼            ▼
                              Stage 7 simulator ──► Stage 8 alerts (needs ML + ingestion)
                                                         │
                                                         ▼
                                              Stage 9 dashboard (needs API + alerts)
                                                         │
                                                         ▼
                                    Stages 10–11 testing & evidence ──► Stage 12 report ──► Stage 13 presentation
```

Key dependency: the **synthetic data generator** is shared by the ML training pipeline and the live simulator. Building it once (as a library) keeps training data and live data statistically consistent.

---

## 5. Assumptions (to be stated in the report, per brief NB 1)

| # | Assumption | Why it is reasonable |
|---|---|---|
| A1 | Sensor readings are simulated in software; no hardware | Explicitly permitted (brief NB 3) |
| A2 | Patients are adult outpatients (18+) monitored at home | Trust context is outpatient clinics |
| A3 | Normal/Warning/Critical labels are derived from an **adapted subset of NEWS2** scoring (HR, SpO2, systolic BP, temperature) plus glucose and diastolic-BP thresholds drawn from published guidance. NEWS2's respiration rate, consciousness and supplemental-oxygen parameters are not monitored, so this is *not* NEWS2 | NEWS2 is the UK standard early-warning score (Royal College of Physicians, 2017); limitation stated honestly |
| A4 | Ground-truth labels come from the simulator's *latent physiological state* (e.g. "deteriorating"), not only from thresholds applied to the observed noisy reading | Avoids the model merely re-learning the threshold rules (see risk R1) |
| A5 | Patient risk category is a weighted score of conditions, age band, and synthetic history (e.g. admissions in last 12 months) | Brief rule 1; scoring documented, not clinically validated |
| A6 | Each patient has one primary assigned clinician; an admin can reassign | Brief says "the assigned clinician" (singular) |
| A7 | "Alert to the clinician" means an in-dashboard alert stored in the database; email/SMS are future work (or a simulated notifier) | Prototype scope; no real messaging of synthetic patients |
| A8 | The system runs locally in Docker; a cloud deployment is described and justified but not required | Brief allows "local simulation tool"; avoids cost |
| A9 | Default thresholds are general-adult values; clinicians can override per patient (e.g. chronic COPD target SpO2 88–92%) | Brief rule 10 "where clinically appropriate" |
| A10 | The prototype is an educational system, **not** a medical device and not clinically validated | MI 8; would fall under UK MHRA software-as-a-medical-device rules if deployed |

---

## 6. Items requiring tutor clarification

Please raise these with Dr Abdullah (or check Canvas) before or during Week 1 of implementation.

| # | Question | Why it matters |
|---|---|---|
| Q1 | What is the expected **word count** (or page range) for the technical report? The brief does not state one. | Report planning |
| Q2 | Is a **patient-facing view** expected, or is a clinician/admin dashboard sufficient? (Brief says "if implemented".) | Scope |
| Q3 | Is it acceptable to train on **fully synthetic data** whose labels come from a documented simulation, or does the tutor prefer an open dataset (e.g. from UCI/Kaggle) for part of the evaluation? | ML credibility (risk R1) |
| Q4 | How should the **code repository** be submitted: GitHub link, zip upload, or both? Any file-size or Turnitin requirements? (The brief's "Other requirements" section is blank.) | Submission |
| Q5 | Is **Docker** expected to be used in the live demo, or is running locally fine? | Demo planning |
| Q6 | Is there a required **report template**, title page format, or appendix limit? | Formatting |
| Q7 | What is the module's policy on **AI-assisted development** and how should it be declared? The brief warns that inappropriate AI use may be penalised. | Academic integrity — **important** |
| Q8 | Are the presentation slides submitted separately, and is there a Q&A after the 10 minutes? | Presentation planning |

> **Note on Q7.** Because this project is being developed with AI assistance, you should confirm what is permitted, keep a record of how AI was used, declare it as required, and make sure you understand and can explain every part of the code and report in the live demonstration.

---

## 7. Requirements traceability (skeleton)

The full table (requirement → implementation → evidence → test → status) is maintained in `docs/requirements_traceability.md` and is completed during Stages 5–14. Every FR/NFR ID above will appear there.
