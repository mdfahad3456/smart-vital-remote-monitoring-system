---
title: "Smart Vitals: An Integrated Intelligent System for Remote Patient Monitoring"
subtitle: "Technical Report — CMS22301 Intelligent Systems and Emerging Technologies (Level 6, 40 credits)"
author:
  - "Student name: ____________________   Student ID: ____________"
  - "Tutor: Dr Saima Abdullah · Ravensbourne University London"
date: "Submission deadline: Friday 11 December 2026, 16:00"
lang: en-GB
---

**Educational prototype.** Smart Vitals uses only synthetic data, is not a medical device and has not been clinically validated. All patients named in this report and in the system are invented identities.

**Repository:** the complete source code, trained model, test evidence and screenshots accompany this report (see Appendix A for the structure and Appendix B for run instructions).

```{=openxml}
<w:p><w:r><w:br w:type="page"/></w:r></w:p>
```

# Abstract

Remote patient monitoring (RPM) aims to detect deterioration in people with chronic conditions early enough to avoid emergency admissions. This report presents Smart Vitals, a working prototype Intelligent Patient Monitoring System built for a fictional NHS-style provider, MedLink Community Health Trust. Simulated wearables stream heart rate, SpO₂, blood pressure, temperature and (for diabetic patients) glucose through an edge gateway with a persistent store-and-forward buffer into a FastAPI backend backed by PostgreSQL. A data-quality layer separates sensor faults from clinical change before a machine-learning model classifies each valid reading as Normal, Warning or Critical. Patient-specific thresholds and absolute safety limits act as a safety net, and an alert service with persistence, de-duplication, escalation and cooldown notifies the assigned clinician on a role-protected Streamlit dashboard.

Four supervised models and a rule baseline adapted from NEWS2 were compared on a synthetic cohort of 80 patients (230,400 readings), split by patient to avoid leakage. Histogram gradient boosting was selected on the validation set. On 12 unseen test patients it achieved accuracy 0.981, macro-F1 0.936 and Critical recall 0.926 (precision 0.936), against macro-F1 0.573 and Critical recall 0.342 for the rule baseline. Replaying the test patients through the deployed alert policy detected all 20 Critical episodes (median delay 0 minutes) with 0.83 false alerts per patient-day and no alerts raised on faulty sensor data. All 72 automated tests pass (87 % statement coverage), and a scripted end-to-end demonstration passed 8 of 8 checks. The report critically evaluates model choice and the edge/cloud split. It also covers security, privacy, ethics and sustainability, and is explicit that every result comes from synthetic data and does not establish clinical performance.

# 1. Introduction

Long-term conditions such as hypertension, diabetes and cardiac arrhythmia account for a large share of unplanned hospital use. RPM records patients' vital signs at home and sends them to clinicians, so that deterioration can be acted on before it becomes an emergency. Machine learning (ML) promises to make such monitoring scalable by flagging the few readings that matter among the many that do not, but it brings real risks: missed deterioration, alarm fatigue, opaque decisions and the handling of highly sensitive health data (Rajkomar, Dean and Kohane, 2019).

This report documents the design, implementation, testing and evaluation of Smart Vitals, a prototype built to the assessment brief for MedLink Community Health Trust. It covers all six required outputs: a critical comparison of technologies (§7), the working system (§§9–15), the ethical, security, privacy and sustainability assessment (§§17–19), testing with ML metrics (§§13, 16), this report, and the presentation plan (Appendix F).

Two principles have shaped the work. First, **every number in this report comes from code that was actually run**: metrics are written by the training scripts, the test table is generated from the JUnit output of the test run, and every screenshot is a real render of the live system. Second, **synthetic data is always labelled as such**, and the limits of what it can show are stated plainly (§20).

# 2. Background and problem statement

MedLink operates outpatient clinics for patients with hypertension, diabetes and cardiac arrhythmia, and wants to pilot remote monitoring. The brief requires a system that continuously ingests IoT-style readings, classifies each reading (or sequence) as Normal, Warning or Critical with ML, alerts the assigned clinician automatically on Critical readings, restricts each clinician to their own patients, keeps a historical record for trend analysis, handles missing or anomalous data without false or missing alerts, allows per-patient thresholds, and reflects emerging-technology principles such as an edge/cloud split, APIs and containerisation.

The core technical problem is **reliable classification under imperfect data**. Home sensors produce dropouts, probe slips, motion artefacts and frozen values; networks drop; packets are retransmitted. A naïve system either alarms on every artefact (alarm fatigue; Sendelbach and Funk, 2013) or silently ignores missing data (missed deterioration). The brief's rule 9, handling anomalies "without generating false or missing alerts", is therefore treated as a central design requirement rather than an edge case.

The evidence base for RPM is mixed. A systematic review of RPM and acute care use found reductions in admissions in about half of the studies that reported them, mainly for cardiovascular disease and COPD (Taylor et al., 2021). This argues for careful evaluation rather than assumed benefit, and it is reflected in the conservative claims made here.

# 3. Project aims and objectives

**Aim.** Design, build and evaluate a working prototype IPMS that integrates simulated IoT data collection, an evaluated ML risk model, automated alerting and a secure clinician dashboard, using an architecture that reflects emerging-technology principles.

| # | Objective | Measure of success | Outcome |
|---|---|---|---|
| O1 | Critically compare ≥ 2 technology approaches | Documented comparison with justified choice | ML models (§7.1) and edge vs cloud (§7.2) |
| O2 | Simulate realistic multi-patient sensor streams with faults | 12 concurrent patients, configurable interval, 6 fault types | Achieved (§14.2) |
| O3 | Train and evaluate ≥ 2 ML models with required metrics | Accuracy, precision, recall, F1, confusion matrix on unseen patients | 4 models + baseline (§13) |
| O4 | Generate correct, non-duplicated alerts | Critical episodes detected; no alerts from faulty data | 20/20 episodes, 0 fault alerts (§13.6) |
| O5 | Clinician dashboard with live updates, history and configuration | All MI 2.5 views implemented | Achieved (§15) |
| O6 | Secure, role-based access | Clinicians see only assigned patients; tests prove it | 14 security tests pass (§17) |
| O7 | Systematic testing with genuine evidence | Automated test table, screenshots, e2e run | 72/72 tests, 8/8 e2e checks (§16) |

# 4. Literature review

## 4.1 Remote monitoring and early-warning scores

The UK standard for detecting acute deterioration is the National Early Warning Score 2 (NEWS2), which aggregates scores for respiration rate, SpO₂, systolic blood pressure, pulse, consciousness and temperature (Royal College of Physicians, 2017). NEWS2 was designed for hospital observations, not continuous home monitoring, and Smart Vitals does not measure respiration rate or consciousness. The project therefore uses an *adapted subset* of NEWS2 parameter bands only as (a) a baseline and (b) a safe fallback, and labels it clearly as "not NEWS2". Condition-specific thresholds come from national guidance: severe hypertension is a clinic blood pressure of 180/120 mmHg or higher (NICE, 2019), and hypoglycaemia levels 1 and 2 are glucose below 70 and 54 mg/dL respectively (American Diabetes Association Professional Practice Committee, 2025).

## 4.2 Machine learning for physiological deterioration

Tree-based methods are well suited to tabular physiological features. CART decision trees produce human-readable rules (Breiman et al., 1984; Quinlan, 1986) but have high variance. Random forests reduce variance by averaging many decorrelated trees (Breiman, 2001), and gradient-boosted trees build an ensemble sequentially to correct earlier errors; histogram-based implementations such as LightGBM make this fast on large data (Ke et al., 2017). A large benchmark across 45 tabular datasets found that tree-based models remain state of the art on medium-sized tabular data compared with deep learning (Grinsztajn, Oyallon and Varoquaux, 2022), which supports this project's decision not to use neural networks (§7.1.3). For unlabelled anomaly detection, Isolation Forest isolates unusual points with few random splits (Liu, Ting and Zhou, 2008).

Evaluation practice matters as much as model choice. On imbalanced problems precision–recall analysis is more informative than ROC analysis (Saito and Rehmsmeier, 2015). Splitting time-series records at row level lets near-duplicate consecutive readings from the same person appear in both training and test sets, a form of leakage that inflates scores (Kaufman et al., 2012); patient-level splitting avoids it.

## 4.3 Safety, bias and explainability

Rajkomar, Dean and Kohane (2019) highlight explainability, distribution shift and human oversight as conditions for clinical ML. Obermeyer et al. (2019) showed that a widely used algorithm under-referred Black patients because it used cost as a proxy for need, a warning that label choice encodes bias. Sensor bias is equally relevant to RPM: pulse oximeters overestimate SpO₂ in Black patients more often, leading to occult hypoxaemia (Sjoding et al., 2020). Per-prediction explanation methods such as SHAP attribute model outputs to features (Lundberg and Lee, 2017). Alarm fatigue, where clinicians become desensitised by excessive alarms, is a documented patient-safety concern (Sendelbach and Funk, 2013).

## 4.4 Edge, fog and cloud computing

Cloud computing provides on-demand, shared, elastic resources (Mell and Grance, 2011). Edge computing moves processing close to data sources to reduce latency and bandwidth and to keep working when connectivity fails (Shi et al., 2016; Satyanarayanan, 2017), and fog computing describes an intermediate layer between devices and cloud (Bonomi et al., 2012). For IoT messaging, MQTT is the standard lightweight publish–subscribe protocol (OASIS, 2019). These ideas inform the hybrid design in §7.2.

## 4.5 Gap addressed

Most published RPM prototypes either apply fixed thresholds or report ML accuracy on readings without examining the *alerting* behaviour that clinicians actually experience. This project evaluates both: reading-level classification metrics, and an alert-level replay that measures episode detection, delay and false alerts per patient-day under the deployed policy (§13.6). It also measures how well the data-quality layer separates faults from deterioration (§13.7).

# 5. Requirements

The full requirements analysis (around 60 functional and 14 non-functional requirements with IDs) is in `docs/stage-1-2/01_assessment_understanding_and_requirements.md`. The requirement-to-evidence mapping is in `docs/requirements_traceability.md` and is summarised in the final checklist (Appendix D). Requirements are grouped as patient management (FR-PM), IoT collection (FR-IOT), ML (FR-ML), alerts (FR-AL), dashboard (FR-DB), security (FR-SEC), history (FR-HD), error handling (FR-ER), and non-functional requirements for performance, reliability, security, privacy, usability, maintainability, portability, reproducibility, sustainability, transparency and integrity of evidence.

**Assumptions** (brief NB 1) are listed in Appendix C. The most important are: all data is synthetic; labels come from a latent simulated state (§11.2); risk categories use a documented scoring rule (§10.3); a clinician alert is an in-dashboard alert stored in the database; and the system runs locally in Docker or natively, with a real cloud deployment described rather than built.

# 6. Technology stack

| Layer | Choice | Main reason (full comparison in `docs/stage-1-2/02_…`) |
|---|---|---|
| Language | Python 3.13 | One language for ML, API, simulator and dashboard |
| API | FastAPI 0.162 + Uvicorn | Typed validation at the boundary, OpenAPI docs, dependency-injected RBAC |
| Database | PostgreSQL 16, SQLAlchemy 2.1 | Relational integrity for access control; partial unique index enforces alert de-duplication |
| ML | scikit-learn 1.9 (Pedregosa et al., 2011), pandas, NumPy | All candidate models in one library; CPU-only; small artefacts |
| Dashboard | Streamlit 1.67 + Plotly | Fast to build a data-heavy UI; holds no business logic (calls the API with the user's JWT) |
| Security | PyJWT, argon2-cffi | Stateless tokens; Argon2id is OWASP's first-choice password hash (OWASP, n.d.) |
| IoT | Python simulator + edge gateway, SQLite buffer | Shares the generator with training; persistent store-and-forward |
| Deployment | Docker + Docker Compose | One-command start; four services |
| Testing | pytest, coverage, Playwright | Unit, integration, security, reliability, ML and UI evidence |

**Deviation from Stage 2.** HTTP REST was used for ingestion. MQTT, listed as an optional enhancement, was not added: time was prioritised for robustness features required by the brief (§21 lists it as future work). The ML model selected by the experiment was gradient boosting rather than the provisional random forest (§13.4).

# 7. Critical comparison of technologies

## 7.1 Comparison 1: machine-learning approaches

### 7.1.1 How the candidates work

- **Logistic regression**: a linear model of the log-odds of each class; simple and calibrated, but cannot represent interactions without manual feature crosses.
- **Decision tree (CART)**: recursively splits features at thresholds that maximise class purity, giving if-then rules (Breiman et al., 1984).
- **Random forest**: hundreds of trees, each trained on a bootstrap sample with random feature subsets, voting together (Breiman, 2001).
- **Histogram gradient boosting (HGB)**: trees added sequentially, each fitted to the errors of the ensemble so far, on binned features for speed (Ke et al., 2017).
- **Isolation Forest**: unsupervised; anomalies are isolated by random partitioning in fewer steps (Liu, Ting and Zhou, 2008).
- **Adapted-NEWS2 rules**: fixed parameter bands with aggregate scoring (Royal College of Physicians, 2017).

### 7.1.2 Evaluation against the project's criteria

| Criterion | Rules | Logistic reg. | Decision tree | Random forest | HGB | Isolation Forest |
|---|---|---|---|---|---|---|
| Test macro-F1 (§13) | 0.573 | 0.610 | 0.886 | **0.939** | 0.936 | n/a (anomaly only) |
| Test Critical recall / precision | 0.342 / 0.965 | 0.940 / 0.466 | 0.962 / 0.856 | 0.936 / 0.936 | 0.926 / 0.936 | 0.787 recall at 5 % FPR |
| 5-fold CV macro-F1 (mean ± sd) | — | — | 0.876 ± 0.015 | 0.939 ± 0.007 | **0.940 ± 0.007** | — |
| Model size (uncompressed) | 0 | 3 KB | 50 KB | **36 MB** | 1.07 MB | — |
| Median single-reading latency | ≈0 | 0.21 ms | 0.08 ms | **32.9 ms** | 1.9 ms | — |
| Explainability | Full | Coefficients | Readable rules | Needs post-hoc method | Needs post-hoc method | Score only |
| Handles trends and interactions | No | Weakly | Yes | Yes | Yes | Yes |
| Needs labels | No | Yes | Yes | Yes | Yes | No |
| Scalability (training) | n/a | Good | Excellent | Parallel, heavy | Fast | Fast |
| Security/robustness | Predictable, easy to game | Sensitive to outliers | Brittle at split points | Robust | Robust | Flags unusual input |
| Implementation complexity | Very low | Low | Low | Low | Low | Low |

The table shows a clear split. The rules are precise (when they say Critical they are usually right) but miss two-thirds of Critical readings, because they look at single readings against population thresholds and ignore trends and personal baselines. Logistic regression can reach high Critical recall only by flooding the clinician with false Critical calls (precision 0.466). A single decision tree is respectable and fully explainable, but it is clearly less accurate and less stable than the ensembles. Random forest and HGB are statistically indistinguishable on accuracy (their CV intervals overlap). HGB is, however, **34× smaller and 17× faster** per prediction, which matters for an edge deployment, for running cost and for sustainability (§19).

### 7.1.3 Why not deep learning?

Recurrent or convolutional networks could model raw sequences, but the problem is tabular with 33 engineered features, and the benchmark evidence favours tree ensembles on such data (Grinsztajn, Oyallon and Varoquaux, 2022). Deep models would add GPU cost, tuning effort and opacity without a demonstrated gain. They are listed as future work if real waveform data becomes available.

### 7.1.4 Decision

**Histogram gradient boosting** is the deployed classifier, selected on the validation set by the pre-registered criteria (§13.4). Explanations are produced per prediction by an occlusion method (§12.5). Isolation Forest runs alongside it as an "unusual for this patient" flag, but does not drive alerts, because it cannot tell harmless from harmful anomalies. The rules remain as the fallback when the model is unavailable.

## 7.2 Comparison 2: edge computing vs cloud computing

| Dimension | Edge (home gateway) | Cloud (central service) |
|---|---|---|
| How it works | Processing on or near the device; only results or filtered data sent | All data sent to shared, elastic central compute (Mell and Grance, 2011) |
| Latency | Milliseconds, independent of network | Network-dependent |
| Resilience | Keeps working offline; can buffer and raise local alerts | Blind during outages unless data is buffered upstream |
| Bandwidth and cost | Less data sent | Everything sent and stored |
| Compute | Constrained | Elastic; can run heavier models, retrain |
| Model management | Hard: many devices, version drift | One version, easy rollback and audit |
| Context available | Only local recent data | Full history, assignments, thresholds |
| Security | Smaller exposure in transit; but physically accessible, hard to patch | Central hardening and monitoring; single high-value target |
| Privacy (UK GDPR) | Supports data minimisation | Easier consistent retention, audit and subject-access processes; UK residency must be ensured |
| Scalability | Compute scales with homes; fleet operations do not | Elastic; centralised operations |
| Sustainability | Fewer transmissions; many always-on devices and e-waste | Efficient shared data centres; continuous storage cost |

**Decision: a hybrid split.** The edge gateway does what must work without a network and benefits from being near the sensor. That means local quality checks, a hard-safety-limit check that raises a *local* alert even when offline, duplicate suppression, a persistent SQLite store-and-forward buffer and heartbeats. The cloud tier does what needs history, governance and central control: ML inference with patient context, thresholds, alerting, storage, authentication and audit. ML was placed in the cloud because its features need the patient's recent history and clinician-set thresholds, because model versions must be centrally auditable, and because outpatient monitoring tolerates seconds of latency. The demonstration run showed this split working: during a 40-second outage the gateways buffered every reading, raised eight local hard-limit alerts for a deteriorating patient, and replayed 30 readings as LATE afterwards, with nothing lost (§16.4).

The same run exposed a genuine trade-off. The cloud cannot tell a switched-off device from a network outage, so all gateways silent for longer than the 30-second timeout produced "no contact" technical alerts, which auto-resolved on reconnection. This is the safe behaviour (silence is never assumed to mean "stable"), but it shows that the timeout must be tuned against expected outages. The alert wording was refined to say so (§20).

# 8. System requirements summary

Functional scope: patient management with risk categorisation; simulated ingestion for five vital signs; Normal/Warning/Critical ML classification; Critical and Warning alerts with de-duplication; clinician dashboard (overview, patients, detail, alerts, configuration); RBAC; history and trends; robust error handling. Non-functional targets and measured results:

| NFR | Target | Measured |
|---|---|---|
| End-to-end latency | ≤ 5 s reading-to-dashboard | Ingestion is synchronous; dashboard polls every 5 s (configurable 2–60 s), so worst case ≈ 5 s plus request time |
| ML inference | < 50 ms | 1.9 ms median per reading (HGB) |
| Concurrency | ≥ 10 patients | 12 patients streamed concurrently in the demo; 1,104 readings acknowledged in ≈ 7.5 minutes |
| No data loss in outages | 0 lost | 0 left in buffers after a 40 s outage; 30 replayed as LATE |
| Portability | One command | `docker compose up --build` (config validated; see §20 for build verification) |
| Reproducibility | Fixed seeds | Generator, splits and models seeded; dataset hash recorded |

# 9. System architecture and design

![High-level architecture (implemented).](../diagrams/01_architecture.png){width=100%}

The backend is a **modular monolith**: one FastAPI service with clearly separated modules for ingestion, data quality, ML runtime, thresholds, alerts, authentication, audit and connection monitoring. Four containers make up the stack: `db`, `api`, `simulator` and `dashboard`. A full microservice split would add network hops, service discovery and distributed transactions without benefit at this scale (Kleppmann, 2017; Tanenbaum and Van Steen, 2007). The module boundaries mean the ML runtime or alert service could later become separate services. One shared Python package, `smartvitals_core`, holds the vital constants, quality rules, feature engineering, generator, risk scoring and alert policy. It is imported by training, backend and simulator alike, so **training and live behaviour cannot diverge**; a unit test proves features computed online equal those computed offline (TC-U12).

![Data flow for one reading (implemented).](../diagrams/02_data_flow.png){width=100%}

**REST API.** 29 operations on 24 paths under `/api/v1`: authentication (`/auth/login`, `/auth/token`, `/auth/me`, `/auth/change-password`); patients (list, create, detail, update, assignment, readings, latest, thresholds, monitoring-config); device ingestion (`/ingest/readings`, `/ingest/heartbeat`, `/ingest/config`); alerts (list, detail, acknowledge, resolve); dashboard summary; clinicians; audit logs; model info; health. Interactive OpenAPI documentation is served at `/docs`.

# 10. Database design

![Entity–relationship diagram (implemented, key columns shown).](../diagrams/03_erd.png){width=100%}

## 10.1 Tables

Fifteen tables: `users`, `clinicians`, `patients`, `conditions`, `patient_conditions`, `monitoring_configs`, `patient_thresholds`, `devices`, `sensor_readings`, `model_versions`, `ml_predictions`, `alerts`, `alert_events`, `patient_alert_state` and `audit_logs`. Primary keys are UUIDs for people, devices and alerts, which avoids guessable sequential identifiers, and big integers for high-volume readings and logs.

## 10.2 Constraints that enforce requirements

- `UNIQUE(device_id, sequence_no)` on readings makes ingestion **idempotent** (FR-IOT-08).
- A **partial unique index** on `alerts(patient_id, alert_type) WHERE status <> 'RESOLVED'` means the database itself refuses a second open alert of the same type for a patient. De-duplication therefore does not rely on application code alone (FR-AL-05).
- CHECK constraints restrict roles, risk categories, quality statuses, classes, alert types and statuses, and monitoring settings (for example interval 1–3600 s), and require PATIENT users to be linked to a patient.
- `ix_readings_patient_time(patient_id, measured_at)` supports history and trend queries. The "latest reading per patient" query uses a single window-function query instead of one query per patient.
- Timestamps are stored in UTC (`timestamptz`). Device time (`measured_at`) and arrival time (`received_at`) are both kept, which makes lateness measurable.

## 10.3 Risk categorisation

`risk_score = Σ condition weights (hypertension 1, type 2 diabetes 1, type 1 diabetes 2, arrhythmia 2) + 1 if ≥ 2 conditions + age points (0/1/2 for < 50, 50–69, ≥ 70) + admissions in last 12 months (0/1/2)`; 0–2 Low, 3–4 Medium, ≥ 5 High. This is a documented assumption (Appendix C), recalculated automatically whenever conditions, age or admissions change.

# 11. Dataset and preprocessing

## 11.1 Why synthetic data

The brief forbids real patient data. Credentialed clinical databases require approvals beyond the scope of an undergraduate module, and open wearable datasets do not contain labelled deterioration in chronic-disease outpatients with all five required vitals. A purpose-built generator was therefore written (`shared/smartvitals_core/generator.py`). **All data, labels and results in this report are synthetic.**

## 11.2 Generator design and labels

Each synthetic patient has an age, sex, conditions, prior admissions and a personal **baseline** that depends on their conditions. People with hypertension have higher resting blood pressure; atrial fibrillation gives a faster, noisier heart rate; diabetic patients have glucose with meal-related peaks. Readings are generated once per simulated minute from the baseline plus a circadian rhythm, slow random drift, measurement noise and **benign confounders**: activity bursts that raise heart rate and blood pressure without clinical concern, and post-meal glucose peaks.

Deterioration comes from **episodes**: infection, respiratory, hypertensive crisis (hypertension only), arrhythmia (AF only), and hypo- and hyperglycaemia (diabetes only). Each has a characteristic multi-vital pattern and an intensity that ramps up (gradual over 20–90 readings, or acute over 4–8), plateaus and recovers. The **ground-truth label comes from the latent level** (≥ 0.6 Critical, ≥ 0.25 Warning), *not* from thresholds applied to the noisy observed reading. This choice is the main defence against "circular ML", where a model merely re-learns threshold rules. It gives the model a genuine task: inferring the hidden state from noisy, person-specific, trending observations.

**Faults** are injected independently and recorded in a `fault` column: whole-device dropouts, single missing values, probe-slip and motion artefacts, flatlines (frozen values) and physically impossible values. Faults never change the latent label, so the quality layer can be evaluated against known ground truth.

![Example synthetic patient: latent Warning (orange) and Critical (red) periods.](../../ml/reports/figures/example_trajectory.png){width=85%}

## 11.3 Dataset

80 patients × 2,880 one-minute readings (two simulated days) = **230,400 readings** (seed 42; dataset hash `cd1737…` recorded in the model metadata). After the quality layer: 221,019 VALID, 7,927 MISSING, 1,267 SUSPECT_ARTEFACT and 187 INVALID. Only VALID/LATE readings are used for the clinical model; faulty readings are handled upstream, as in production.

## 11.4 Preprocessing and missing values

1. Every reading is passed in time order through the **same data-quality function the backend uses**, with the patient's history.
2. Readings with missing required vitals, impossible values or suspected artefacts are excluded from the clinical dataset. Missing values are **not imputed into clinical decisions**, because imputing a value for a missing SpO₂ would invent clinical evidence.
3. Rolling-window features are computed over the patient's previous *valid* readings only, so gaps shorten windows rather than introducing fake values.
4. For non-diabetic patients the glucose features take a neutral filler value with a `glucose_monitored = 0` indicator, rather than being treated as missing.

## 11.5 Feature engineering (33 features)

For each vital: the current value; **delta from the patient's enrolment baseline**; 5-reading rolling mean; 10-reading least-squares **slope** (trend); and for heart rate and SpO₂, a 10-reading standard deviation (variability, which is important for AF). Patient context features: age, number of conditions, hypertension, diabetes and AF indicators, risk score and glucose-monitored flag. Baseline deltas personalise the model: a systolic pressure of 160 mmHg is ordinary for some hypertensive patients and abnormal for others.

# 12. Machine-learning methodology

![ML workflow (implemented).](../diagrams/04_ml_workflow.png){width=80%}

## 12.1 Split

`GroupShuffleSplit` by patient: **train 56 patients (154,766 readings), validation 12 (33,159), test 12 (33,094)**. No patient appears in more than one set (asserted in code, and tested by TC-M03). Class distribution in the test set: 28,895 Normal, 2,690 Warning and 1,509 Critical, so Critical is about 4.6 % of readings.

## 12.2 Imbalance

Class weights (`balanced` or `balanced_subsample`) were used for every learner, rather than oversampling such as SMOTE (Chawla et al., 2002), because weighting needs no synthetic minority points and was sufficient.

## 12.3 Tuning and thresholds

Small grids were searched on the validation set, using macro-F1. Then, because a missed Critical reading is the worst error, each model's **Critical decision threshold** was tuned on the *validation* set: the reading is Critical if P(Critical) ≥ t, otherwise the more likely of Normal and Warning, with t the largest value giving validation Critical recall ≥ 0.95.

## 12.4 Selection criteria (fixed in Stage 2 before any result)

(1) Critical recall ≥ 0.95, (2) macro-F1, (3) Warning/Critical precision, (4) explainability, (5) latency and size. Selection used **validation** results only; the test set was used once, for reporting.

## 12.5 Explanation and anomaly score at runtime

For each Warning or Critical prediction, the backend measures how much the predicted-class probability falls when each vital's features are reset to the patient's baseline (an occlusion explanation, model-agnostic in the spirit of Lundberg and Lee, 2017). It stores the top drivers with their values, baselines and trends. This was chosen over the SHAP library to avoid a heavy dependency, at the cost of not accounting for feature interactions as rigorously. Isolation Forest, trained only on Normal training readings with baseline-relative features, adds an anomaly score and flag.

## 12.6 Additional analyses

5-fold `GroupKFold` cross-validation for stability; permutation feature importance; performance by age band, condition and episode type; a **robustness cohort** of 20 new patients with 1.5× noise and 3× fault rate; evaluation of the quality layer against injected faults; latency and model size; and an **alert-level replay** (§13.6).

# 13. Model training and evaluation

All figures in this section are produced by `ml/training/train.py` and `ml/training/evaluate_alerting.py` (full output in `ml/reports/metrics.json`, `alert_evaluation.json`). The full training run took 422 seconds on a 2-core CPU. **Data is synthetic; these are simulated evaluation results, not clinical performance.**

## 13.1 Validation results and selection

| Model (best parameters) | Validation macro-F1 at tuned threshold | Validation Critical recall | Tuned Critical threshold |
|---|---|---|---|
| HistGradientBoosting (learning rate 0.15, 31 leaves) | **0.947** | 0.950 | 0.73 |
| RandomForest (depth 22, min leaf 3, 150 trees) | 0.943 | 0.950 | 0.53 |
| DecisionTree (depth 14, min leaf 20) | 0.861 | 0.957 | 0.35 |
| LogisticRegression (C = 0.1) | 0.700 | 0.955 | 0.09 |
| Adapted-NEWS2 rules (no tuning) | 0.569 | — | — |

All four learners reached the Critical-recall target on validation, so the second criterion decided: **HGB was selected** (macro-F1 0.947 vs 0.943). The margin over random forest is small and within cross-validation variability (§13.3), so criterion 5 is also relevant: HGB is 34× smaller and 17× faster (§7.1.2). The Stage 2 document had named random forest as provisional; the evidence changed that decision, which is the purpose of pre-registering criteria instead of picking a model in advance.

## 13.2 Test results (12 unseen patients, 33,094 readings)

| Model | Accuracy | Macro P | Macro R | Macro F1 | Critical P | Critical R | Critical F1 | Critical AP |
|---|---|---|---|---|---|---|---|---|
| Logistic regression | 0.831 | 0.559 | 0.733 | 0.610 | 0.466 | 0.940 | 0.624 | 0.923 |
| Decision tree | 0.959 | 0.851 | 0.929 | 0.886 | 0.856 | 0.962 | 0.906 | 0.950 |
| Random forest | 0.981 | 0.934 | 0.944 | 0.939 | 0.936 | 0.936 | 0.936 | 0.985 |
| **HGB (selected)** | **0.981** | **0.930** | **0.943** | **0.936** | **0.936** | **0.926** | **0.931** | **0.983** |
| Adapted-NEWS2 rules | 0.904 | 0.749 | 0.512 | 0.573 | 0.965 | 0.342 | 0.505 | — |

Per-class results for the selected model: Normal P 0.995 / R 0.990 / F1 0.993; Warning P 0.858 / R 0.915 / F1 0.885; Critical P 0.936 / R 0.926 / F1 0.931.

![Model comparison on unseen test patients.](../../ml/reports/figures/model_comparison.png){width=80%}

![Confusion matrices for the selected model (left) and the rule baseline (right), test set.](../../ml/reports/figures/confusion_HistGradientBoosting.png){width=46%} ![](../../ml/reports/figures/confusion_Rules_NEWS2_adapted.png){width=46%}

**Selected-model confusion matrix (rows actual, columns predicted N/W/C):** Normal [28,600, 295, 0]; Warning [135, 2,460, 95]; Critical [0, 112, 1,397]. No Critical reading was predicted Normal, and no Normal reading was predicted Critical: every error is between *adjacent* severity levels. This is the clinically tolerable error pattern.

**Rule baseline:** Normal [28,871, 24, 0]; Warning [2,149, 522, 19]; Critical [63, 930, 516]. The rules called 63 Critical readings Normal and caught only 34 % of Critical readings, mostly because they ignore trends and personal baselines.

**Honest shortfall.** The Critical threshold tuned to give recall 0.95 on validation gave **0.926 on test**, below the target. Reading-level recall alone therefore did not meet criterion 1 on unseen patients. The deployed system adds patient thresholds and hard limits, and alerts work at episode level; §13.6 shows that, at alert level, all test Critical episodes were detected. The gap still matters and is discussed in §20.

![Precision–recall curves for the Critical class (test).](../../ml/reports/figures/pr_curve_critical.png){width=62%}

## 13.3 Stability (5-fold patient-grouped cross-validation on train + validation)

| Model | Macro-F1 mean ± sd | Critical recall mean ± sd |
|---|---|---|
| Decision tree | 0.876 ± 0.015 | 0.931 ± 0.008 |
| Random forest | 0.939 ± 0.007 | 0.947 ± 0.012 |
| HGB | 0.940 ± 0.007 | 0.947 ± 0.017 |

Random forest and HGB cannot be separated on accuracy. The decision tree is reliably about 6 points lower in macro-F1.

## 13.4 What the model relies on

![Permutation importance (drop in test macro-F1 when a feature is shuffled).](../../ml/reports/figures/feature_importance.png){width=62%}

The most important features are **deltas from the patient's own baseline** (heart rate, SpO₂, systolic BP, glucose) and short rolling means. This supports the design hypothesis that personalisation, not population thresholds, drives performance, and it matches the explanations shown to clinicians.

## 13.5 Subgroups, episode types and robustness

| Subgroup (test) | Patients | Macro-F1 | Critical recall | False-positive rate on Normal |
|---|---|---|---|---|
| Age < 50 | 3 | 0.920 | 0.888 | 0.95 % |
| Age 50–69 | 7 | 0.941 | 0.944 | 1.06 % |
| Age ≥ 70 | 2 | 0.952 | 0.976 | 0.98 % |
| Hypertension | 8 | 0.932 | 0.924 | 1.01 % |
| Diabetes | 6 | 0.936 | 0.908 | 0.99 % |
| Atrial fibrillation | 2 | 0.965 | 0.971 | 1.08 % |
| During benign activity bursts | 11 | n/a | n/a | **0.78 %** |

By episode type, Critical recall was 0.98 (hyperglycaemia), 0.95 (arrhythmia), 0.94 (infection, respiratory), 0.90 (hypertensive) and **0.77 (hypoglycaemia)**. Hypoglycaemia is the weak point. Its glucose fall and the accompanying heart-rate rise overlap with ordinary post-meal variation and activity, and there are few hypoglycaemic test readings (91), so this estimate is uncertain. Subgroup sizes are very small (2–8 patients), so these results show where to look, not proven differences.

**Robustness cohort** (20 new patients, 1.5× measurement noise, 3× faults): macro-F1 **0.922**, Critical precision 0.942 and recall 0.928, versus rules macro-F1 0.576 and Critical recall 0.355. Performance degraded gracefully.

**Isolation Forest** (unsupervised): ROC-AUC 0.952 for abnormal vs normal; at a threshold giving about 5 % false positives on validation normals, recall 0.61 for Warning-or-worse and 0.79 for Critical. This is useful as a secondary "unusual pattern" flag, but too weak to drive alerts, which confirms §7.1.4.

## 13.6 Alert-level evaluation (what clinicians experience)

Test patients were replayed through the exact deployed decision and alert functions. A simulated clinician resolves an alert after 30 consecutive Normal classifications. A Critical episode counts as detected if a Critical alert is open at any point during it, including one raised early.

| Policy | Critical episodes detected | Alert already open at onset | Median / P90 delay (min) | Warning+ episodes detected | Alerts | False alerts / patient-day | Alerts on faulty data |
|---|---|---|---|---|---|---|---|
| Rules only (p = 2) | 10/20 (50 %) | 2 | 5 / 22 | 61.2 % | 39 | 0.00 | 0 |
| Thresholds + hard limits only | 20/20 | 8 | 0 / 11 | 91.8 % | 85 | 0.83 | 0 |
| ML only | 20/20 | 3 | 2 / 7 | 100 % | 69 | 0.00 | 0 |
| **Deployed, persistence 2** | **20/20** | **8** | **0 / 7** | **100 %** | **90** | **0.83** | **0** |
| Deployed, persistence 1 | 20/20 | 13 | 0 / 2 | 100 % | 124 | 2.17 | 0 |
| Deployed, persistence 3 | 20/20 | 7 | 2 / 8 | 98.0 % | 81 | 0.58 | 0 |

This table shows the system's central trade-off. ML alone detected every episode with **no false alerts**, but two minutes later (median) than the deployed combination. The default thresholds catch some episodes earlier, but cost 0.83 false alerts per patient-day. Persistence trades sensitivity against alarm burden: 1 reading gives 2.17 false alerts per day, 3 readings give 0.58. **Persistence 2 with thresholds was deployed** because it gave the fastest detection at a moderate false-alert rate, and because clinicians can reduce false alerts per patient by tuning thresholds (brief rule 10), which is exactly what the configuration screen is for. With only 20 Critical episodes in 24 patient-days, the 100 % figure has a wide uncertainty interval and must not be over-read.

## 13.7 Data-quality layer evaluation

Against injected-fault ground truth across all 230,400 readings: **missing values, dropouts and impossible values were detected 100 %**, artefact spikes 84.1 % and flatlines 56.1 %. Flatlines are only detectable once enough identical values accumulate. Of readings flagged as faulty, 99.5 % really were faulty. Crucially, only **26 of 13,078 clean Critical readings (0.2 %)** were mistaken for artefacts, and these are recovered on the next reading by the confirmation rule. 726 faulty readings (0.3 %) passed as valid, mostly the early part of flatlines.

An early version wrongly flagged 5.7 % of genuine Critical readings as faults. Investigation showed two causes, both fixed before the final run: the generator could push simulated physiology beyond sensor plausibility limits, and atrial-fibrillation heart-rate swings looked like spikes. The second was fixed with a patient-aware artefact tolerance (§20).

# 14. Implementation

About 7,700 lines of Python across six packages (Appendix A).

## 14.1 Ingestion pipeline (`backend/app/services/ingestion.py`)

For each reading in device-time order: duplicate check → quality assessment against the last 25 stored readings → store → if VALID/LATE, compute features from the last 10 valid readings plus the current one, predict, explain, score anomaly, compare with patient thresholds and hard limits → apply the alert policy → update sensor-health counters and device status. The whole batch is **one database transaction**: on a database error nothing is partly written, the API returns 503, and the gateway keeps the batch for retry (TC-R01).

**Final classification** = max(ML class, threshold class), forced to Critical if a valid value breaches an absolute hard limit (for example SpO₂ < 85 %, systolic ≥ 230 mmHg). MISSING readings are never classified by the model; only the vitals that *are* present are checked against hard limits (TC-I11). If the model is missing or throws an error, the adapted-NEWS2 rules classify the reading and the prediction is marked `is_fallback`, and the health endpoint reports fallback mode (TC-R03, TC-R04).

## 14.2 IoT simulation and edge gateway (`simulator/`)

One thread per patient generates readings at the interval configured in the backend (the gateway polls `/ingest/config`, so changing the interval on the dashboard changes the stream; TC-I22). Each gateway authenticates with a **per-device key** derived by HMAC-SHA256 from a server secret: devices are not user accounts, and a device can only post data for its own patient (TC-I16). The gateway writes every reading to a persistent SQLite buffer *before* sending and deletes it only on acknowledgement, so outages and restarts lose nothing. Readings breaching hard limits jump the queue, and a local alert is logged if the network is down. A control API (port 8100) lets the presenter trigger episodes, faults, outages, disconnections and retransmissions live. A scripted `demo` scenario plays eight events in about four minutes.

## 14.3 Alert service and connection monitor

The alert policy is a pure state machine in `smartvitals_core/alerting.py`, used both by the backend (with state in `patient_alert_state`) and by the offline evaluation. A background task marks devices OFFLINE after their heartbeat timeout and raises a **technical** alert, which auto-resolves on reconnection (TC-R05). Five consecutive unusable readings raise a technical DATA_QUALITY alert, which auto-resolves when valid data returns (TC-I10).

![Alert-generation workflow (implemented).](../diagrams/05_alert_workflow.png){width=95%}

# 15. Dashboard functionality

The Streamlit dashboard has no database access and no business logic: every view calls the API with the signed-in user's token, so the same access rules apply as for any client. Views refresh automatically every 5 seconds (configurable 2–60 s) using Streamlit fragments. Status is always shown as **text and colour**, never colour alone. All screenshots below are genuine captures of the running system taken during the scripted demonstration on 6 November 2026 (Appendix E lists all 24).

![Overview as Dr Okafor during the demo: Critical banner for the acute respiratory episode, risk counts, status board sorted by severity, and recent activity.](../evidence/screenshots/B1_critical_overview.png){width=100%}

![Patient detail: current vitals against the patient's baseline, "why was this flagged?" explanation, and trend charts with thresholds (dashed), Warning/Critical markers and sensor issues (grey crosses).](../evidence/screenshots/B1_critical_patient_SV-0002.png){width=100%}

![Alerts: active Critical alert with patient, vitals at trigger, time, clinician and occurrence count; acknowledge/resolve with a note.](../evidence/screenshots/B1_critical_alerts.png){width=100%}

![Separate technical alert when a device is switched off (Casey Underhill, SV-0006), and a Critical alert acknowledged by the clinician.](../evidence/screenshots/F1_supplementary_alerts.png){width=100%}

![Sensor dropout on SV-0004: readings shown as "Not classified" with a technical alert and no clinical alert.](../evidence/screenshots/C2_dropout_patient_SV-0004.png){width=100%}

![Configuration: patient-specific thresholds (validated, audit-logged) and monitoring settings.](../evidence/screenshots/E1_final_config_SV-0001.png){width=100%}

The **Administration** page (admin only) provides clinician management, patient registration with automatic risk calculation and device provisioning, reassignment, an audit-log viewer and model information with test metrics. An optional **patient portal** (brief rule 5) shows a patient only their own readings.

![Patient portal (patient.sv0001): own data only.](../evidence/screenshots/E3_portal.png){width=100%}

# 16. Testing methodology and results

## 16.1 Strategy

1. **Automated tests (pytest):** 72 tests in five groups — unit (21), integration (22), security (14), reliability (9) and ML (6). They run against **PostgreSQL 16**, with a fresh, seeded database for each test, and were also run on SQLite to show portability (both 100 % pass). Each test's docstring declares its ID, description, input and expected result. `scripts/generate_test_report.py` builds the test-case table from the JUnit XML of the actual run, so *actual result* and *pass/fail* cannot be hand-written.
2. **End-to-end system test:** the scripted demo on the full live stack (PostgreSQL, API, 12-patient simulator, dashboard), checked through the public APIs by `scripts/verify_demo.py`.
3. **UI evidence:** Playwright with headless Chrome captured screenshots of the live dashboard at scripted moments.
4. **ML evaluation:** §13.

## 16.2 Results summary

**72 / 72 tests passed; statement coverage 87 %** (core logic: quality 100 %, alert policy 100 %, features 99 %, alert service 98 %, ingestion 96 %, access-control dependencies 96 %). Full table: `docs/evidence/test-results/test_cases.md` (excerpt in Appendix D).

| Required test (MI §7) | Test ID(s) | Result |
|---|---|---|
| Successful authentication | TC-S01 | Pass |
| Invalid login (and lockout) | TC-S02, TC-S03 | Pass |
| Patient creation | TC-I02, TC-I03 | Pass |
| Patient assignment | TC-I04 | Pass |
| Sensor data ingestion | TC-I05, TC-I15, TC-I16 | Pass |
| Normal readings | TC-I05 | Pass |
| Warning readings | TC-I06 | Pass |
| Critical readings | TC-I07, TC-I08 | Pass |
| Automatic alert generation (incl. de-duplication, escalation) | TC-I07, TC-I09, TC-I20 | Pass |
| Historical data retrieval | TC-I17 | Pass |
| Patient-specific thresholds | TC-I18, TC-I19 | Pass |
| Missing sensor readings | TC-I10, TC-I11, TC-U02 | Pass |
| Delayed readings | TC-I14, TC-U07, TC-R06 | Pass |
| Invalid sensor values | TC-I13, TC-U04 | Pass |
| Clinician access restrictions | TC-S07, TC-S08, TC-S09, TC-S10, TC-S11 | Pass |
| Dashboard updates | TC-I21 + live screenshots | Pass |
| Database failures | TC-R01, TC-R02 | Pass |
| Model prediction errors | TC-R03, TC-R04 | Pass |
| Sensor disconnection, network interruption | TC-R05 – TC-R09 | Pass |

## 16.3 Defects found and fixed through testing

Testing found real defects, which were fixed rather than worked around:

- The quality layer flagged genuine Critical readings as faults (§13.7).
- The trend chart crashed on mixed timestamp formats under pandas 3.
- The chart line broke incorrectly across differently spaced history.
- Alert messages went stale while vitals snapshots updated.
- The retransmission test re-sent only one reading.

The tests also confirmed intended behaviour that first looked like failures. Identical repeated test values were correctly flagged as a frozen sensor, and a sudden jump to Critical values is held as a suspected artefact for one reading before being confirmed.

## 16.4 End-to-end demonstration run (8 / 8 checks passed)

| Scripted event (t, s) | Patient | Observed system behaviour |
|---|---|---|
| Gradual infection, Warning (20) | SV-0001 | 43 Warning classifications; no premature Critical alert |
| Acute respiratory, Critical (45) | SV-0002 | One Critical alert created at t ≈ 66 s; further triggers updated it (57 occurrences, no duplicates) |
| SpO₂ probe slip (70) | SV-0003 | SpO₂ 60 % reading flagged SUSPECT_ARTEFACT, not classified, **no clinical alert** |
| Sensor dropout (85) | SV-0004 | 8 MISSING readings, not classified; technical alert raised, auto-resolved when data resumed; no clinical alert |
| Network outage, 40 s, all gateways (110) | all | Readings buffered at the edge; 8 local hard-limit alerts for SV-0002 while offline; **0 readings lost**, 30 replayed as LATE |
| Gateway retransmission (150) | SV-0005 | 5 readings re-sent → 5 duplicates reported, 0 stored |
| Device switched off, 60 s (165) | SV-0006 | Device marked OFFLINE after 39 s; technical "no contact" alert; auto-resolved on reconnection; no clinical alert |
| Hypertensive crisis (180) | SV-0007 | Warning then Critical classifications; one Critical alert (hard limit: diastolic 132 mmHg) |

Gateways acknowledged 1,104 readings with no uplink failures apart from the deliberate outage. Evidence: `docs/evidence/test-results/e2e_demo_verification.json`, `demo_run_simulator.log` and screenshot sets A–F.

# 17. Security and access control

| Control | Implementation | Evidence |
|---|---|---|
| Authentication | Username/password → signed JWT (HS256, 60 min expiry, issuer and expiry required) | TC-S01, TC-S06 |
| Password storage | Argon2id (argon2-cffi defaults per RFC 9106), automatic re-hash on login; strength policy | TC-S04, TC-S12 |
| Brute force | 5 failures → 15-minute lockout; identical message for wrong user and wrong password | TC-S02, TC-S03 |
| RBAC | ADMIN, CLINICIAN, PATIENT; role dependencies on every endpoint | TC-S11 |
| Object-level authorisation | One function decides patient access for every patient-scoped endpoint (OWASP API1:2023; OWASP, 2023) | TC-S08, TC-S09, TC-S10 |
| Device authentication | Per-device HMAC-derived keys, separate from users; device may only post its own patient's data | TC-I16 |
| Input validation | Pydantic schemas; type errors rejected (422); impossible values stored as INVALID, never classified | TC-I13 |
| Injection | ORM-parameterised queries only | Code review |
| Account lifecycle | Deactivated users' existing tokens stop working immediately | TC-S13 |
| Accountability | Append-only audit log of logins, denials, record views, configuration and alert actions | TC-S08, TC-I18, screenshot E1 |
| Headers / least exposure | nosniff, DENY framing, no-store caching; DB port not published; containers run as non-root | TC-S14, Dockerfiles |
| Secrets | From environment (`.env`, git-ignored); `.env.example` documents generation | Repository |

**Residual vulnerabilities** (honest assessment): TLS is not terminated in the prototype (a reverse proxy with HTTPS is needed in deployment); JWTs cannot be revoked before expiry except by deactivating the user; demo passwords are documented and must be changed; the simulator control API is unauthenticated (it is a demo tool, separate from the clinical API, and must not be deployed); there is no rate limiting beyond account lockout; device keys are derived from one server secret, so leaking that secret compromises all devices (per-device stored secrets or certificates would be better); and the database is not encrypted at rest beyond what the host provides.

# 18. Ethical and privacy considerations

## 18.1 Privacy and UK GDPR

Health data is special category data, requiring both an Article 6 lawful basis and an Article 9 condition (ICO, n.d.-b). The prototype processes **no personal data at all**: every identity is invented and flagged `is_synthetic`. The design nevertheless applies the UK GDPR principles a real deployment would need (ICO, n.d.-a):

- **Data minimisation:** only the five vitals the brief requires; glucose only for diabetic patients; no location, contact or free-text symptom data.
- **Purpose limitation:** data is used for monitoring and alerting only.
- **Storage limitation:** retention periods would be set by the Trust's records-management policy and enforced by scheduled deletion or anonymisation; this is **not implemented** in the prototype and is listed as future work.
- **Integrity and confidentiality:** §17.
- **Accountability:** audit log; documented assumptions; DPIA recommended before any pilot.
- **Consent and transparency:** in a real service the lawful basis would usually be provision of health care rather than consent, but patients must still be told what is monitored, who sees it and what happens to alerts. The patient portal supports transparency.

## 18.2 Bias

The model learns whatever the generator encodes, so the generator's assumptions are the model's assumptions. Its patients have no ethnicity, skin tone or device-fit variation, so known real-world sensor biases, such as pulse oximetry overestimating SpO₂ in Black patients (Sjoding et al., 2020), are **not represented and cannot be detected** by this evaluation. As Obermeyer et al. (2019) show, label definitions themselves can embed inequity. Subgroup results (§13.5) are reported to establish the practice, but subgroups of 2–8 patients cannot establish fairness.

## 18.3 False positives and false negatives

A false negative (missed Critical) can harm a patient. A false positive costs clinician time and, at scale, trust. The design treats them asymmetrically: Critical thresholds are tuned for recall, hard limits bypass persistence, Critical alerts are never suppressed by cooldown, and missing data never silences an alert on values that *are* present. Alarm burden is then controlled with persistence, de-duplication and per-patient thresholds. The alert-level table (§13.6) makes the trade-off visible rather than hidden.

## 18.4 Explainability and human oversight

Every Warning or Critical reading shows *why*: threshold breaches, model drivers with values, baselines and trends, and model probabilities. The dashboard states that the system is decision support. Clinicians acknowledge and resolve alerts with notes. The system never acts on the patient (no medication change, no automatic escalation to emergency services), keeping a human in the loop for every clinical decision.

## 18.5 Regulation

Software intended to detect deterioration and inform clinical management would probably qualify as a medical device in Great Britain, regulated by the MHRA, which has published specific guidance on software and AI as a medical device (MHRA, n.d.). Smart Vitals is an educational prototype, not a medical device, and must not be used for clinical decisions.

# 19. Sustainability and societal implications

**Computing resources.** Model choice was partly a sustainability decision. HGB is 1.07 MB and predicts in about 2 ms on a CPU, against 36 MB and about 33 ms for random forest: roughly 17× less CPU time per prediction at the same accuracy. Full training takes 7 minutes on a 2-core laptop CPU, with no GPU. Following Lannelongue, Grealey and Inouye (2021), the carbon footprint of computation scales with runtime, hardware and the carbon intensity of the electricity grid, so lightweight models, infrequent retraining and choice of hosting region all reduce impact.

**Storage.** One reading is a narrow row (about 200 bytes with indexes). At the demo's 5-second interval that is about 17,280 readings per patient per day. Clinically, 1-minute averages would cut this 12-fold, so a real deployment should down-sample at the edge and apply the retention policy.

**Cloud and maintainability.** One modular service, a single shared domain package, pinned dependencies, 87 % test coverage and Docker reduce long-term maintenance effort. Fewer, smaller services also means less idle infrastructure.

**Societal implications.** Remote monitoring can reduce travel and allow earlier intervention, but evidence of reduced admissions is mixed (Taylor et al., 2021). It also risks **digital exclusion**: older, poorer or less digitally confident patients, and those without reliable broadband, may benefit least. The edge buffering helps with poor connectivity but not with devices people cannot afford or use. Accessibility measures in the dashboard (text plus colour, plain-language patient view) are a start. A real service would need assisted set-up, loaned devices, non-digital alternatives and evaluation of who benefits. Technology cannot replace clinical judgement or relationships, and alert workload must be resourced, or monitoring simply moves risk onto overstretched staff.

# 20. Limitations

1. **Synthetic data throughout.** The model learned a generator written by the author. High scores show the pipeline works and that ML adds value *under the generator's assumptions*; they say nothing about real patients. Labels from a latent state reduce, but do not remove, circularity.
2. **Reading-level Critical recall on test (0.926) is below the 0.95 target**; alert-level detection was 20/20 but on a small number of episodes.
3. **Hypoglycaemia detection is weakest** (Critical recall 0.77).
4. **Flatline detection is slow** (56 % recall) and some faulty readings pass as valid (0.3 %).
5. **The cloud cannot distinguish a network outage from a switched-off device**: a 40 s outage produced "no contact" technical alerts for every patient (auto-resolved). The alert wording was changed afterwards to say so. The demo screenshots show the earlier wording, because the evidence run used the build current at the time.
6. **Docker images were not built in the development environment**, because its network blocked container registries. The Compose file was validated, and the full stack was run and tested natively against PostgreSQL 16. Building and running with `docker compose up --build` must be verified on the presentation machine before the demo (Appendix B).
7. The Swagger UI at `/docs` loads assets from a public CDN, so no screenshot of it was captured offline. The API itself is unaffected.
8. NEWS2 is only partly represented (no respiration rate or consciousness).
9. Explanations use occlusion, not SHAP, so feature interactions are only partly reflected.
10. No retention job, TLS termination, token revocation or MQTT transport.
11. Dashboard behaviour was tested by API-level tests and screenshots, not automated UI assertions.

# 21. Future improvements

- Validate on open or credentialed real-world datasets and with clinicians.
- Calibrate probabilities and report calibration curves.
- Train a dedicated hypoglycaemia model using CGM rate-of-change.
- Add MQTT transport with a broker container.
- Run a compressed model at the edge for offline classification.
- Per-device certificates, TLS, token revocation, rate limiting and secrets management.
- Retention and anonymisation jobs.
- SHAP explanations and clinician usability testing.
- A TimescaleDB extension for long histories.
- Federated learning so raw data stays local.
- Notifications by SMS or app, with escalation rotas.
- Automated UI tests and CI pipeline.

# 22. Conclusion

Smart Vitals meets the brief's functional requirements in a working, tested prototype. It covers simulated IoT ingestion with edge buffering; a data-quality layer that separates sensor faults from deterioration; a model selected on pre-registered criteria from four candidates and a rule baseline; automated, de-duplicated, explainable alerts; a role-secured live dashboard with history, trends and per-patient configuration; and container configuration for one-command deployment. Patient-level evaluation shows a large and consistent advantage of personalised ML over threshold rules on synthetic data. Alert-level replay and a live end-to-end run show the system detecting deterioration without alerting on faulty data.

Its most important limitation is also its most important lesson: performance on synthetic data is a test of the engineering, not of clinical value. The next step is not a better model but real data, clinical validation and attention to who the technology might leave behind.

# 23. References

American Diabetes Association Professional Practice Committee (2025) '6. Glycemic goals and hypoglycemia: Standards of Care in Diabetes—2025', *Diabetes Care*, 48(Supplement 1), pp. S128–S145. doi:10.2337/dc25-S006.

Bonomi, F., Milito, R., Zhu, J. and Addepalli, S. (2012) 'Fog computing and its role in the internet of things', in *Proceedings of the First Edition of the MCC Workshop on Mobile Cloud Computing*. New York: ACM, pp. 13–16.

Breiman, L. (2001) 'Random forests', *Machine Learning*, 45(1), pp. 5–32.

Breiman, L., Friedman, J.H., Olshen, R.A. and Stone, C.J. (1984) *Classification and regression trees*. Belmont, CA: Wadsworth.

Chawla, N.V., Bowyer, K.W., Hall, L.O. and Kegelmeyer, W.P. (2002) 'SMOTE: synthetic minority over-sampling technique', *Journal of Artificial Intelligence Research*, 16, pp. 321–357.

Grinsztajn, L., Oyallon, E. and Varoquaux, G. (2022) 'Why do tree-based models still outperform deep learning on typical tabular data?', in *Advances in Neural Information Processing Systems 35 (NeurIPS 2022) Datasets and Benchmarks Track*.

Information Commissioner's Office (n.d.-a) *A guide to the data protection principles*. Available at: https://ico.org.uk (Accessed: 6 November 2026).

Information Commissioner's Office (n.d.-b) *Special category data*. Available at: https://ico.org.uk (Accessed: 6 November 2026).

Kaufman, S., Rosset, S., Perlich, C. and Stitelman, O. (2012) 'Leakage in data mining: formulation, detection, and avoidance', *ACM Transactions on Knowledge Discovery from Data*, 6(4), article 15.

Ke, G., Meng, Q., Finley, T., Wang, T., Chen, W., Ma, W., Ye, Q. and Liu, T.-Y. (2017) 'LightGBM: a highly efficient gradient boosting decision tree', in *Advances in Neural Information Processing Systems 30*, pp. 3146–3154.

Kleppmann, M. (2017) *Designing data-intensive applications*. Sebastopol, CA: O'Reilly Media.

Lannelongue, L., Grealey, J. and Inouye, M. (2021) 'Green algorithms: quantifying the carbon footprint of computation', *Advanced Science*, 8(12), 2100707. doi:10.1002/advs.202100707.

Liu, F.T., Ting, K.M. and Zhou, Z.-H. (2008) 'Isolation forest', in *2008 Eighth IEEE International Conference on Data Mining*. Pisa: IEEE, pp. 413–422.

Lundberg, S.M. and Lee, S.-I. (2017) 'A unified approach to interpreting model predictions', in *Advances in Neural Information Processing Systems 30*, pp. 4765–4774.

Medicines and Healthcare products Regulatory Agency (n.d.) *Medical devices: software and artificial intelligence (AI)*. Available at: https://www.gov.uk/government/publications/software-and-artificial-intelligence-ai-as-a-medical-device (Accessed: 6 November 2026).

Mell, P. and Grance, T. (2011) *The NIST definition of cloud computing*. NIST Special Publication 800-145. Gaithersburg, MD: National Institute of Standards and Technology.

National Institute for Health and Care Excellence (2019) *Hypertension in adults: diagnosis and management* (NICE guideline NG136; last updated 2023). London: NICE.

OASIS (2019) *MQTT version 5.0*. OASIS Standard, 7 March.

Obermeyer, Z., Powers, B., Vogeli, C. and Mullainathan, S. (2019) 'Dissecting racial bias in an algorithm used to manage the health of populations', *Science*, 366(6464), pp. 447–453.

OWASP (2023) *OWASP API Security Top 10 – 2023*. OWASP Foundation.

OWASP (n.d.) *Password storage cheat sheet*. Available at: https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html (Accessed: 6 November 2026).

Pedregosa, F., Varoquaux, G., Gramfort, A., Michel, V., Thirion, B., Grisel, O., Blondel, M., Prettenhofer, P., Weiss, R., Dubourg, V., Vanderplas, J., Passos, A., Cournapeau, D., Brucher, M., Perrot, M. and Duchesnay, É. (2011) 'Scikit-learn: machine learning in Python', *Journal of Machine Learning Research*, 12, pp. 2825–2830.

Quinlan, J.R. (1986) 'Induction of decision trees', *Machine Learning*, 1(1), pp. 81–106.

Rajkomar, A., Dean, J. and Kohane, I. (2019) 'Machine learning in medicine', *New England Journal of Medicine*, 380(14), pp. 1347–1358.

Royal College of Physicians (2017) *National Early Warning Score (NEWS) 2: standardising the assessment of acute-illness severity in the NHS*. London: RCP.

Saito, T. and Rehmsmeier, M. (2015) 'The precision-recall plot is more informative than the ROC plot when evaluating binary classifiers on imbalanced datasets', *PLoS ONE*, 10(3), e0118432.

Satyanarayanan, M. (2017) 'The emergence of edge computing', *Computer*, 50(1), pp. 30–39.

Sendelbach, S. and Funk, M. (2013) 'Alarm fatigue: a patient safety concern', *AACN Advanced Critical Care*, 24(4), pp. 378–386.

Shi, W., Cao, J., Zhang, Q., Li, Y. and Xu, L. (2016) 'Edge computing: vision and challenges', *IEEE Internet of Things Journal*, 3(5), pp. 637–646.

Sjoding, M.W., Dickson, R.P., Iwashyna, T.J., Gay, S.E. and Valley, T.S. (2020) 'Racial bias in pulse oximetry measurement', *New England Journal of Medicine*, 383(25), pp. 2477–2478.

Tanenbaum, A.S. and Van Steen, M. (2007) *Distributed systems: principles and paradigms*. 2nd edn. Upper Saddle River, NJ: Pearson Prentice Hall.

Taylor, M.L., Thomas, E.E., Snoswell, C.L., Smith, A.C. and Caffery, L.J. (2021) 'Does remote patient monitoring reduce acute care use? A systematic review', *BMJ Open*, 11(3), e040232. doi:10.1136/bmjopen-2020-040232.

# 24. Appendices

## Appendix A — Repository structure

```
fahad/
├── README.md                   setup, run and demo instructions
├── docker-compose.yml          db · api · simulator · dashboard
├── .env.example                configuration template (no secrets)
├── shared/smartvitals_core/    vitals, quality, features, generator, risk, rules, alerting
├── backend/app/                FastAPI: core, db (session, seed), models, schemas, api/v1, services, ml_runtime
├── ml/training/                dataset.py, train.py, evaluate_alerting.py
├── ml/models/                  smartvitals_classifier.joblib, isolation_forest.joblib, model_metadata.json
├── ml/reports/                 metrics.json, model_comparison.md, alert_evaluation.*, figures/
├── simulator/                  sensors/, gateway/, scenarios/, run_simulator.py
├── dashboard/                  app.py, views/ (8 pages), components/ (api, ui, charts)
├── tests/                      unit/, integration/, security/, ml/ (72 tests)
├── scripts/                    reset_db, backfill_history, run_local.sh, capture_screenshots,
│                               verify_demo, generate_test_report
└── docs/                       brief/, stage-1-2/, diagrams/, report/, presentation/, evidence/
```

## Appendix B — How to run

See `README.md`. In short: `cp .env.example .env`, edit the secrets, then `docker compose up --build` and open http://localhost:8501. Without Docker: start PostgreSQL, install `requirements-dev.txt`, then run `python scripts/reset_db.py --yes`, `python scripts/backfill_history.py --hours 3` and `bash scripts/run_local.sh demo`. Tests: `pytest`. Retrain: `python ml/training/train.py && python ml/training/evaluate_alerting.py`.

## Appendix C — Assumptions

A1 software-simulated sensors; A2 adult outpatients at home; A3 adapted NEWS2 subset plus NICE/ADA-derived glucose and diastolic bands (hyperglycaemia bands 250/400 mg/dL are a project assumption); A4 labels from a latent simulated state; A5 documented risk-score rule; A6 one assigned clinician per patient; A7 alerts are in-dashboard and stored (no SMS/e-mail); A8 local Docker deployment, cloud described; A9 general adult default thresholds, overridable per patient; A10 educational prototype, not a medical device; A11 features defined in reading steps (the simulator's interval maps steps to wall-clock time); A12 the cloud treats silence beyond the heartbeat timeout as "no contact", never as "stable".

## Appendix D — Final requirements checklist and test excerpt

The full requirement-by-requirement checklist (requirement, implementation status, evidence location, testing status, outstanding work) is `docs/FINAL_CHECKLIST.md`; the generated test table is `docs/evidence/test-results/test_cases.md`.

## Appendix E — Evidence index

Screenshots (`docs/evidence/screenshots/`): A1 normal monitoring (login, overview, patients); B1 Critical episode as Dr Okafor (overview, alerts, patient detail); C1 network outage (simulator buffers, artefact patient); C2 dropout patient; D1 after disconnection; E1 final state (hypertensive patient, configuration, administration, audit log, model, alert history); E2 access control as Dr Patel (only 4 assigned patients); E3 patient portal; F1–F2 supplementary capture of an active disconnection alert and an acknowledged Critical alert. Test evidence (`docs/evidence/test-results/`): `junit.xml`, `pytest_output.txt`, `coverage.txt`, `test_cases.md`, `e2e_demo_verification.json`, `demo_run_simulator.log`. ML evidence: `ml/reports/` and copies in `docs/evidence/ml-results/`.

## Appendix F — Presentation and demonstration plan

Slides: `docs/presentation/Smart_Vitals_Presentation.pptx`. Minute-by-minute script and live-demo runbook with a fallback plan: `docs/presentation/demo_script.md`.

## Appendix G — Declaration of AI assistance

Generative AI (Anthropic Claude, used as a coding and writing assistant) was used to help design, implement, test and document this project, including drafting code, tests, diagrams and text in this report. All results were produced by running the code; no metrics, screenshots or test outcomes were written by hand. **The student must confirm the module's policy on AI use with the tutor, declare this assistance as required, review and understand every component, and revise this report in their own words before submission.** The project log (`docs/progress_log.md`) records how AI assistance was used.
