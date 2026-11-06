# Smart Vitals — Stage 2: Technology Research, Comparison and Selection

Status: DRAFT for approval. Model choices below are **provisional**: the final model is chosen from real experiment results in Stage 6, using the selection criteria fixed in §1.5 *before* any results exist. References are listed in `docs/report/references.md`; each must be checked against the original source before it goes into the report.

---

> **Outcome (added 6 Nov 2026, after implementation):** the experiment selected **Histogram Gradient Boosting**, not the provisional Random Forest. Both reached the validation recall target; HGB had higher validation macro-F1 (0.947 vs 0.943) and is 34× smaller and 17× faster. Decisions D1–D5 were taken as recommended (Streamlit; REST ingestion with MQTT deferred; optional patient portal **implemented**; fully synthetic data; hybrid edge/cloud). See the technical report §7 and §13.


## 1. Comparison 1 — Machine learning approaches for vital-sign classification

### 1.1 The learning problem

- **Input:** a reading from one patient at time *t*, plus engineered features from a sliding window of that patient's recent valid readings (e.g. last 5 and 15 minutes): current values, rolling mean/std, slope (trend), change from the patient's personal baseline, and patient context (age band, conditions, risk category).
- **Output:** one of three ordered classes, Normal / Warning / Critical.
- **Properties that drive model choice:**
  - **Tabular, low-dimensional** data (≈ 20–40 features), not images or raw waveforms.
  - **Imbalanced** classes: most readings are Normal; Critical is rare but the most important to get right.
  - **Asymmetric error cost:** a missed Critical (false negative) is far more harmful than a false Warning, but too many false alarms cause *alarm fatigue*, where clinicians start ignoring alerts (Sendelbach and Funk, 2013).
  - **Explainability is required**: a clinician must be able to see *why* a reading was flagged (Rajkomar, Dean and Kohane, 2019).
  - **Must run cheaply** on modest hardware and potentially at the edge.

### 1.2 Candidates

| | Decision Tree (CART) | Random Forest | Isolation Forest | Histogram Gradient Boosting | Baselines |
|---|---|---|---|---|---|
| **How it works** | Recursively splits the feature space on the threshold that best separates classes (Gini/entropy), producing if-then rules (Breiman et al., 1984; Quinlan, 1986) | Ensemble of many decision trees, each trained on a bootstrap sample with a random subset of features at each split; prediction by majority vote/averaged probability (Breiman, 2001) | Unsupervised: isolates points with random splits; anomalies need fewer splits to isolate, so short path length = anomalous (Liu, Ting and Zhou, 2008) | Trees built sequentially, each correcting the errors of the previous ones, on binned features (as in LightGBM; Ke et al., 2017) | (a) adapted NEWS2-style threshold rules on the single reading; (b) multinomial logistic regression |
| **Advantages** | Fully transparent rules a clinician can read; very fast; tiny model | Much lower variance than one tree; strong on tabular data with little tuning; handles non-linear interactions; gives probabilities and feature importances; robust to noisy readings | Needs **no labels**; detects "unusual for this patient" patterns the label rules never anticipated; fast | Often the most accurate on tabular data; native missing-value support; handles imbalance with class weights | Rules: zero training, clinically familiar. LR: simple, calibrated, interpretable coefficients |
| **Disadvantages** | High variance: small data changes → different tree; overfits unless depth-limited; axis-aligned splits approximate smooth physiology poorly | Less transparent than one tree (needs SHAP or similar for per-prediction explanation); larger model; slower than a single tree | Gives an anomaly score, **not** Normal/Warning/Critical; cannot tell bad-anomalous from harmless-anomalous; contamination parameter must be guessed | More hyperparameters; easier to overfit; harder to explain; sequential training is slower | Rules: ignore trends and context; brittle at thresholds. LR: linear boundaries miss interactions |
| **Expected performance** | Moderate; good if labels are near-threshold-based | High, stable | Not directly comparable (no 3-class output); measured as anomaly detection recall | Likely similar to or slightly above RF | Lower bound to beat |
| **Scalability** | Excellent | Good; training parallelises across trees; inference O(trees × depth) | Excellent | Good | Excellent |
| **Security / safety implications** | Easy to audit rules; easy to game if thresholds are known | Harder to reverse-engineer; more robust to single-feature manipulation | Can flag sensor tampering or faulty devices as anomalies | Similar to RF | Rules fully predictable |
| **Suitability for RPM** | Good as the explainable comparator | **Strongest fit** for supervised 3-class task | Good **complement**, not a replacement | Strong candidate; less explainable | Required as baselines |
| **Implementation complexity** | Low | Low | Low | Low–Medium | Very low |

All are available in scikit-learn (Pedregosa et al., 2011), which keeps the stack small.

### 1.3 Why not deep learning (LSTM/1D-CNN)?

Recurrent or convolutional networks can model sequences directly, but with ≈ 20–40 tabular features and synthetic data, they would add training cost, tuning effort and opacity without a clear gain; tree ensembles usually match or beat neural networks on tabular data of this size. Windowed features give the tree models the temporal information they need. This is a deliberate, justified exclusion, discussed under future work.

### 1.4 Planned experiment design

1. **Data:** synthetic cohort generated by the shared generator (≈ 60–100 patients × several days at 1-minute resolution ≈ several hundred thousand rows; final size fixed in Stage 6). Labels come from the simulator's **latent physiological state**, not from thresholds on the noisy observed values (Assumption A4).
2. **Split by patient** (`GroupShuffleSplit` / `GroupKFold`), ≈ 70/15/15 train/validation/test. Splitting by row would put near-identical consecutive readings from the same patient in both train and test and inflate scores, which is a form of data leakage (Kaufman et al., 2012).
3. **Missing values:** sensor-fault rows are removed from clinical training (they are handled upstream by the data-quality layer); remaining gaps in window features use forward-fill within a limited horizon plus a "feature missing" indicator.
4. **Imbalance:** class weights (`class_weight="balanced"`), compared with no weighting. Synthetic oversampling (SMOTE; Chawla et al., 2002) only if weighting is insufficient, applied inside training folds only.
5. **Tuning:** small grid/random search on the validation folds (depth, number of trees, min samples per leaf).
6. **Metrics (on the held-out test patients):** accuracy, per-class and macro precision/recall/F1, confusion matrix, Critical-class recall, precision-recall curves (more informative than ROC on imbalanced data; Saito and Rehmsmeier, 2015), inference latency, model size.
7. **Robustness tests:** performance with injected sensor noise and missing features; performance on a held-out "unseen scenario" type.
8. **Isolation Forest:** trained per patient on their Normal readings; evaluated as an anomaly detector against deterioration windows; its score added as an optional feature and as a separate "unusual pattern" flag.

### 1.5 Selection criteria (fixed before results)

1. **Critical recall** on test patients (target ≥ 0.95; a missed Critical is the worst error).
2. **Macro F1** (balance across all three classes).
3. **Warning/Critical precision** (alarm-fatigue control).
4. **Explainability** (can a per-prediction explanation be produced and understood?).
5. **Inference latency and model size** (edge feasibility, sustainability).

### 1.6 Provisional recommendation

**Random Forest as the primary classifier**, with **Decision Tree** as the transparent comparator, **gradient boosting** as the accuracy challenger, the **NEWS2-style rule set** and **logistic regression** as baselines, and **Isolation Forest** as a complementary per-patient anomaly signal. Per-prediction explanations come from tree-based feature contributions (SHAP TreeExplainer; Lundberg and Lee, 2017) or, if that dependency proves too heavy, permutation importance plus the top deviating vitals.

This is provisional. If gradient boosting wins on the criteria above, it will be chosen, and the report will say why.

---

## 2. Comparison 2 — Edge computing vs cloud computing

### 2.1 How each works in remote patient monitoring

- **Cloud computing:** sensors (or a phone/hub) send raw readings over the internet to centralised, on-demand compute and storage (Mell and Grance, 2011), where analytics, storage and dashboards run.
- **Edge computing:** processing happens close to where data is produced, on the wearable, a phone, or a home hub, sending only results or filtered data onward (Shi et al., 2016; Satyanarayanan, 2017). *Fog* computing describes an intermediate tier between devices and cloud (Bonomi et al., 2012).

### 2.2 Critical comparison

| Dimension | Edge (home gateway / device) | Cloud (central service) |
|---|---|---|
| **Latency** | Lowest; works in milliseconds locally | Depends on network; seconds acceptable for outpatient monitoring but not guaranteed |
| **Resilience to network loss** | Keeps working offline; can buffer and still raise a local warning | Blind during outages; readings lost unless buffered upstream |
| **Bandwidth / cost** | Sends less (filtered/aggregated data) | Sends everything; storage and egress cost grows with patients × frequency |
| **Compute power** | Limited CPU, memory, battery | Effectively unlimited; can run heavier models and retrain |
| **Model management** | Hard: updating models across many heterogeneous devices; version drift | Easy: one deployed model version, immediate rollback |
| **Context available** | Only that patient's local, recent data | Full history, all patients, clinician assignments, thresholds |
| **Security** | Raw data stays local (smaller exposure in transit), but devices are physically accessible, hard to patch, and a large attack surface | Centralised hardening, monitoring and access control; but a single high-value target, and data travels over networks |
| **Privacy / UK GDPR** | Supports data minimisation: only necessary data leaves the home | Easier to apply consistent retention, audit and subject-access processes; data residency must be controlled (UK region) |
| **Scalability** | Scales naturally (each home brings its own compute), but operations (fleet management) scale poorly | Scales elastically; operational management is centralised |
| **Sustainability** | Less data transmitted; but many always-on devices and e-waste | Efficient shared data centres; but continuous ingestion and storage of everything has an energy cost |
| **Implementation complexity (prototype)** | Medium: needs buffering, sync, conflict handling | Low–Medium: standard web stack |

### 2.3 Decision: a hybrid edge/cloud split

Neither extreme fits. A pure-edge design cannot provide history, clinician dashboards or central model governance. A pure-cloud design loses data and fails silently during the network outages the brief explicitly requires the system to survive. The prototype therefore uses a **hybrid split**:

| Runs at the **edge gateway** (simulated home hub) | Runs in the **cloud tier** (Docker services) |
|---|---|
| Data-quality checks: range validation, flatline and artefact detection, missing-field detection | ML inference (needs patient history and context; central model versioning) |
| Duplicate suppression (sequence numbers) | Persistent storage, history, trend analysis |
| **Store-and-forward buffer** during network loss, replay on reconnect | Alert service with de-duplication, escalation and lifecycle |
| Hard safety-limit check (e.g. SpO2 < 85 %) that works offline and marks the reading as priority | Authentication, RBAC, audit logging |
| Device heartbeat (lets the cloud tell "sensor disconnected" from "patient stable") | Clinician dashboard and configuration |

**Why ML is in the cloud, not at the edge (justified trade-off):** the window features need the patient's history and the clinician's per-patient thresholds; the model should be updated and audited centrally; and the outpatient use case tolerates a few seconds of latency. The edge keeps the latency-critical and resilience-critical functions. Running a compressed model at the edge is discussed as future work, which links to the module's on-device AI content.

**In the prototype**, the "cloud" is a Docker Compose stack on the laptop. The report explains how it would map onto a real deployment (UK-region cloud, NHS Data Security and Protection Toolkit compliance, managed PostgreSQL, TLS everywhere).

---

## 3. Recommended technology stack

| Layer | Choice | Alternatives considered | Justification |
|---|---|---|---|
| Language | **Python 3.11+** | — | One language across ML, backend, simulator and dashboard; matches module tooling |
| Backend API | **FastAPI** + Uvicorn | Flask, Django REST | Async, automatic OpenAPI docs (useful as test evidence and for Postman), Pydantic validation rejects bad sensor payloads at the boundary, dependency injection makes RBAC checks clean. Django is heavier than needed; Flask needs more add-ons |
| Validation / settings | **Pydantic v2**, pydantic-settings | Marshmallow | Integrated with FastAPI; typed configuration from environment variables |
| Database | **PostgreSQL 16** | SQLite, MongoDB, InfluxDB/TimescaleDB | Relational integrity (FKs, constraints) for the access-control model; strong time-range queries with indexes; production-realistic. SQLite cannot show concurrent ingestion realistically; a pure time-series DB complicates the relational parts. TimescaleDB is noted as future work for scale |
| ORM / migrations | **SQLAlchemy 2.0** + **Alembic** | raw SQL | Safe parameterised queries (SQL injection protection), versioned schema |
| ML | **scikit-learn**, pandas, NumPy, joblib | XGBoost/LightGBM, PyTorch | All candidate models available in one well-documented library; no GPU; small artefacts. HistGradientBoosting covers the boosting comparison without an extra dependency |
| Explainability | **SHAP** (TreeExplainer) — optional | permutation importance | Per-prediction explanation for clinicians; falls back to simpler method if heavy |
| IoT simulation | **Python simulator + edge gateway** (asyncio) | Node-RED | Shares the generator library with ML training; scriptable demo scenarios and fault injection |
| IoT transport | **HTTP REST** (gateway → ingestion API) for the core; **MQTT (Eclipse Mosquitto)** as a recommended enhancement | MQTT only, WebSockets | REST is simplest to secure, test and demo. MQTT is the IoT-native publish/subscribe protocol (OASIS, 2019) and appears in the module (Week 6); adding a Mosquitto container is a strong, low-cost "emerging technology" extra. **Decision needed — see §5** |
| Dashboard | **Streamlit** + **Plotly** | React + Recharts/Plotly.js, Dash | Fastest route to a professional, data-heavy dashboard in the time available; auto-refresh via `st.fragment(run_every=...)`; Plotly gives interactive trend charts. The dashboard holds no business logic: it calls the API with the user's JWT, so security is enforced server-side. React would look more bespoke but would roughly double the frontend effort. **Decision needed — see §5** |
| Auth | **JWT** access tokens (PyJWT), **Argon2id** password hashing (argon2-cffi) | sessions + cookies, bcrypt, OAuth/OIDC | Stateless tokens suit a multi-service API; Argon2id is the current OWASP-recommended password hash. Full OIDC (e.g. NHS login) is future work |
| Containers | **Docker** + **Docker Compose** | Kubernetes | One-command start-up of db, api, simulator, dashboard (and broker); Kubernetes is over-engineering for a prototype |
| Testing | **pytest**, pytest-cov, FastAPI TestClient/httpx, **Postman** collection | unittest | Standard, readable tests; coverage report as evidence; Postman for API-level manual evidence |
| Code quality | ruff (lint + format), mypy (optional) | flake8/black | Single fast tool |
| Notebooks | Jupyter (ML exploration only) | — | Exploratory analysis and figures; production training is a script for reproducibility |

Deliberately **not** used, to avoid over-engineering: Kafka, Kubernetes, separate auth server, Redis (unless needed for alert cooldowns at scale), cloud-provider lock-in.

---

## 4. Additional features (for the 80–100 % band, only after core is complete)

Ranked by value-to-effort:

1. **Explainable predictions** — "why flagged" panel listing the vitals/trends driving each Warning/Critical.
2. **Per-patient anomaly detection** (Isolation Forest) — flags patterns that are unusual *for this patient* even if within general thresholds.
3. **Alert fatigue controls** — persistence confirmation, escalation, acknowledgement with notes, and a measured "alerts per patient-day" figure.
4. **MQTT ingestion** with a broker container (if not adopted in the core).
5. **Sensor-health monitoring** — per-device battery/signal/last-seen status and technical alerts.
6. **Audit log viewer** for administrators (GDPR accountability).
7. Optional **patient-facing view** limited to own data (only if the tutor expects it — Q2).

---

## 5. Decisions needed from you before Stage 3

| # | Decision | Recommendation |
|---|---|---|
| D1 | Dashboard: **Streamlit** or **React**? | Streamlit (time-to-quality); revisit only if you want a bespoke UI and accept the extra work |
| D2 | Ingestion transport: REST only, or REST + **MQTT**? | REST in the core, MQTT added in Week 3 if on schedule |
| D3 | Build the optional **patient-facing view**? | No, unless the tutor says it is expected |
| D4 | Data: fully synthetic, or also test on an open dataset? | Fully synthetic for training; mention open-dataset validation as future work unless the tutor asks (Q3) |
| D5 | Approve the hybrid edge/cloud split and Random Forest as provisional primary model? | Yes |
