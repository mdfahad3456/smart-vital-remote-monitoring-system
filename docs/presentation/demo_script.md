# Smart Vitals — 10-minute presentation and live demonstration runbook

Slides: `Smart_Vitals_Presentation.pptx` (14 slides, speaker notes on every slide). To rebuild them: `node docs/presentation/build_slides.js` (needs `pptxgenjs`; the theme helper path inside the script points to the skill used to generate it, so editing in PowerPoint is simpler).

## Timing (10:00)

| Time | Slides | Content |
|---|---|---|
| 0:00–0:30 | 1 | Title, synthetic-data disclaimer |
| 0:30–1:15 | 2 | Problem: deterioration, imperfect home data, alarm fatigue |
| 1:15–2:00 | 3 | What was built and proved (12 patients, 230,400 readings, 72/72 tests, 8/8 e2e) |
| 2:00–3:00 | 4–5 | Architecture (edge vs cloud) and the data-quality layer |
| 3:00–4:30 | 6–8 | ML method, results, confusion matrices |
| 4:30–5:15 | 9 | Alert-level results and alert policy |
| 5:15–8:45 | 10 | **Live demo** (below) |
| 8:45–9:30 | 12–13 | Security, privacy, ethics, sustainability; limitations |
| 9:30–10:00 | 14 | Conclusion, questions |

Slide 11 (patient detail screenshot) is a spare, used only if the live demo has to be shortened.

## Before the session (15 minutes ahead)

1. `cp .env.example .env` (once), then `docker compose up --build -d`. Wait until `docker compose ps` shows `api` healthy.
   *Without Docker:* start PostgreSQL, then `python scripts/reset_db.py --yes && python scripts/backfill_history.py --hours 3 && bash scripts/run_local.sh normal`.
2. With Docker, add history for nicer trends: `docker compose exec api python /srv/scripts/backfill_history.py --hours 3`.
3. Open http://localhost:8501 in two browser windows: one signed in as `dr.okafor`, one as `admin`. Open the **Simulator control** page in the admin window.
4. Use the `normal` scenario (set `SCENARIO=normal` in `.env`) and trigger events by hand on cue. That is more reliable than the timed `demo` scenario during a talk.
5. Have `docs/evidence/screenshots/` open in a file browser as the fallback.

## Live demo script (about 3.5 minutes)

| Cue | Action (admin window → Simulator control unless stated) | What to say / point at |
|---|---|---|
| 0:00 | In the Okafor window: **Overview** | "Dr Okafor sees only her four assigned patients. Risk categories come from conditions, age and admissions." |
| 0:20 | Trigger: patient **SV-0002**, *Clinical deterioration episode*, type **respiratory**, **CRITICAL**, acute ✓ | "This simulates acute respiratory deterioration at the wearable." |
| 0:40–1:20 | Okafor window: watch the Overview. Within about 30 s the red Critical banner appears. Open **SV-0002** | "Two consecutive Critical classifications raise one alert, with patient ID, vitals, time and clinician. 'Why flagged' shows the drivers. Further readings update the same alert; they do not duplicate it." |
| 1:30 | Trigger: **SV-0003**, *Sensor fault*, **artefact**, vital **spo2** | Open SV-0003: "SpO₂ 60–78 % for one reading is a probe slip. It is flagged as a suspected artefact (grey cross) and not classified, so there is no clinical alert." |
| 1:50 | Trigger: **SV-0004**, *Sensor fault*, **dropout**, duration 8 | "Missing data is never classified as Critical. After 5 unusable readings a separate *technical* alert appears, and it auto-resolves when data returns." |
| 2:30 | Click **Network outage for ALL gateways (30 s)**; refresh the status table | "The edge buffers fill. Nothing is lost. Readings are replayed afterwards and flagged LATE. A gateway can still raise a local alert offline." |
| 3:10 | Okafor window: **Alerts**, type a note and press **Acknowledge** on SV-0002. Admin window: **Administration → Audit log** | "Acknowledgement and every record view are audit-logged." |
| 3:30 | (Optional) sign in as `dr.patel` and show that SV-0002 is not listed | "Object-level access control, enforced by the API and tested." |

If a step fails, say so calmly, switch to the matching screenshot (B1 = Critical, C1 = outage and artefact, C2 = dropout, F1/F2 = technical alert and acknowledgement, E2 = access control) and continue.

## Likely questions (prepared answers)

- **Why not deep learning?** The data is tabular with 33 engineered features; tree ensembles are state of the art there (Grinsztajn et al., 2022), and are cheaper and easier to explain.
- **Isn't synthetic data circular?** Labels come from a hidden simulated state, not thresholds on the noisy reading; confounders, noise and faults are included; a rule baseline shows the task isn't trivial. It still only tests the engineering, which is stated as the main limitation.
- **Why is test Critical recall 0.926, below your 0.95 target?** The threshold was tuned on validation patients and generalised slightly worse. At alert level all 20 Critical episodes were detected, but that is a small sample.
- **What happens if the model crashes?** The rule-based fallback classifies, `is_fallback` is recorded, and the health endpoint shows fallback mode (tests TC-R03/R04).
- **How do you stop alarm fatigue?** Persistence, one open alert per patient (enforced in the database), escalation instead of duplicates, warning cooldown, and per-patient thresholds. False alerts are measured: 0.83 per patient-day.
- **GDPR?** Health data is special category data; the prototype has none. Minimisation, audit, access control and a DPIA/retention plan for any pilot are discussed in report §18.
