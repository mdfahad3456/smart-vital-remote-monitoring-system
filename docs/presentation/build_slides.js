const pptxgen = require("pptxgenjs");
// Optional theme post-processor (was a machine-specific path). Set APPLY_THEME_JS to use one;
// without it the deck is still built with the same colours and fonts set below.
let applyTheme = async () => {};
if (process.env.APPLY_THEME_JS) {
  try { ({ applyTheme } = require(process.env.APPLY_THEME_JS)); } catch (e) { console.warn("APPLY_THEME_JS not loaded:", e.message); }
}
const R = require("path").resolve(__dirname, "../..") + "/";
const THEME = { name: "Smart Vitals", headFontFace: "Cambria", bodyFontFace: "Calibri",
  colors: { dk1: "16262E", lt1: "FFFFFF", dk2: "0B3C49", lt2: "EEF4F5", accent1: "1F7A8C", accent2: "E4572E", accent3: "F2A541", accent4: "2E8B57", accent5: "5F6B7A", accent6: "9BC4CB", hlink: "1F7A8C", folHlink: "5F6B7A" } };
const HEX = THEME.colors;
const pres = new pptxgen(); pres.layout = "LAYOUT_WIDE"; pres.title = "Smart Vitals"; pres.author = "CMS22301 student";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor;
const W = 13.333;
pres.defineSlideMaster({ title: "DARK", background: { color: HEX.dk2 }, objects: [
  { placeholder: { options: { name: "title", type: "title", x: 0.8, y: 2.2, w: 11.7, h: 1.6, fontFace: "Cambria", fontSize: 44, bold: true, color: C.background1, valign: "bottom" }, text: "" } },
  { placeholder: { options: { name: "body", type: "body", x: 0.8, y: 3.95, w: 11.7, h: 1.4, fontSize: 20, color: C.accent6, valign: "top" }, text: "" } } ] });
pres.defineSlideMaster({ title: "CONTENT", background: { color: HEX.lt1 }, margin: [0.5, 0.6, 0.6, 0.6], objects: [
  { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.35, w: 12.1, h: 0.85, fontFace: "Cambria", fontSize: 32, bold: true, color: C.text2, valign: "middle", margin: 0 }, text: "" } },
  { text: { text: "Smart Vitals · educational prototype · synthetic data only", options: { x: 0.6, y: 7.05, w: 8, h: 0.3, fontSize: 10, color: C.accent5, margin: 0 } } } ],
  slideNumber: { x: 12.2, y: 7.05, w: 0.5, h: 0.3, fontSize: 10, color: HEX.accent5 } });

function card(s, x, y, w, h, fill) { s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.12, fill: { color: fill || C.background2 }, line: { color: fill || C.background2 } }); }
function txt(s, t, o) { s.addText(t, Object.assign({ isTextBox: true, margin: 0, fontSize: 15, color: C.text1, valign: "top" }, o)); }
function stat(s, x, y, w, big, label, col) { card(s, x, y, w, 1.9); txt(s, big, { x: x + 0.3, y: y + 0.25, w: w - 0.6, h: 0.9, fontSize: 40, bold: true, color: col || C.accent1, fontFace: "Cambria" }); txt(s, label, { x: x + 0.3, y: y + 1.15, w: w - 0.6, h: 0.65, fontSize: 13, color: C.text1 }); }
function bullets(s, items, o) { s.addText(items.map((t, i) => ({ text: t, options: { bullet: true, breakLine: i < items.length - 1 } })), Object.assign({ isTextBox: true, fontSize: 15, color: C.text1, paraSpaceAfter: 8, valign: "top", margin: 0 }, o)); }
function content(sec, title) { const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: sec }); s.addText(title, { placeholder: "title" }); return s; }

// 1 title
pres.addSection({ title: "Opening" });
let s = pres.addSlide({ masterName: "DARK", sectionTitle: "Opening" });
s.addText("Smart Vitals", { placeholder: "title" });
s.addText("An integrated intelligent system for remote patient monitoring\nCMS22301 Intelligent Systems & Emerging Technologies · Ravensbourne University London", { placeholder: "body" });
txt(s, "Educational prototype · synthetic data only · not a medical device", { x: 0.8, y: 6.5, w: 11, h: 0.4, fontSize: 14, color: C.accent3 });
s.addNotes("30 s. Introduce yourself and the project: a working prototype for MedLink Community Health Trust that collects simulated vital signs, classifies them with machine learning and alerts the assigned clinician. Stress up front: everything is synthetic, it is not a medical device.");

pres.addSection({ title: "Problem" });
// 2 problem
s = content("Problem", "Catch deterioration early without drowning clinicians");
const probs = [["Chronic conditions", "Hypertension, diabetes and arrhythmia patients deteriorate between clinic visits; admissions are often avoidable."], ["Imperfect home data", "Sensors drop out, probes slip, networks fail. Silence must never look like a stable patient."], ["Alarm fatigue", "Too many false alarms and clinicians stop trusting alerts (Sendelbach and Funk, 2013)."]];
probs.forEach((p, i) => { const x = 0.6 + i * 4.1; card(s, x, 1.6, 3.8, 4.2); s.addShape(pres.shapes.OVAL, { x: x + 0.3, y: 1.9, w: 0.7, h: 0.7, fill: { color: i == 2 ? C.accent2 : C.accent1 } }); txt(s, String(i + 1), { x: x + 0.3, y: 1.9, w: 0.7, h: 0.7, align: "center", valign: "middle", fontSize: 22, bold: true, color: C.background1 }); txt(s, p[0], { x: x + 0.3, y: 2.85, w: 3.2, h: 0.5, fontSize: 20, bold: true, color: C.text2, fontFace: "Cambria" }); txt(s, p[1], { x: x + 0.3, y: 3.45, w: 3.2, h: 2.2, fontSize: 15 }); });
txt(s, "Evidence for remote monitoring is mixed (Taylor et al., 2021), so the system must be evaluated on alerts, not just accuracy.", { x: 0.6, y: 6.15, w: 12, h: 0.6, fontSize: 14, italic: true, color: C.accent5 });
s.addNotes("45 s. The brief asks for continuous monitoring, ML classification into Normal/Warning/Critical and automatic alerts. The hard part is reliability: handling missing and faulty data without false or missing alerts (brief rule 9).");

// 3 objectives/what was built
s = content("Problem", "What was built and proved");
stat(s, 0.6, 1.6, 2.9, "12", "patients streamed live through edge gateways");
stat(s, 3.7, 1.6, 2.9, "230,400", "synthetic readings to train and evaluate the model");
stat(s, 6.8, 1.6, 2.9, "72/72", "automated tests pass (87 % coverage)", C.accent4);
stat(s, 9.9, 1.6, 2.8, "8/8", "end-to-end demo checks pass", C.accent4);
bullets(s, ["IoT simulation with 6 fault types and a store-and-forward edge buffer", "Data-quality layer separating sensor faults from deterioration", "4 ML models + rule baseline, split by patient; gradient boosting deployed", "De-duplicated, explainable Warning/Critical alerts + technical alerts", "Role-secured live dashboard, patient portal, audit log, Docker Compose"], { x: 0.6, y: 3.85, w: 12, h: 3 });
s.addNotes("45 s. Summarise objectives and evidence. Every number in this talk comes from code that was run; the test table is generated from the actual test run.");

// 4 architecture
pres.addSection({ title: "Design" });
s = content("Design", "Hybrid edge/cloud architecture");
s.addImage({ path: R + "docs/diagrams/01_architecture.png", x: 0.6, y: 1.35, w: 8.6, h: 2.86 });
card(s, 9.5, 1.35, 3.2, 5.4);
txt(s, "Why hybrid", { x: 9.75, y: 1.55, w: 2.8, h: 0.45, fontSize: 18, bold: true, color: C.text2, fontFace: "Cambria" });
bullets(s, ["Edge: quality pre-check, offline hard-limit alerts, buffering, heartbeats", "Cloud: ML needs patient history, thresholds and central model governance", "Outpatient care tolerates seconds of latency, not data loss"], { x: 9.75, y: 2.1, w: 2.8, h: 4.5, fontSize: 14 });
bullets(s, ["FastAPI modular monolith + PostgreSQL 16 (15 tables)", "One shared core package: training and live code cannot diverge", "Streamlit dashboard holds no data: every call carries the user's JWT"], { x: 0.6, y: 4.5, w: 8.6, h: 2.3, fontSize: 15 });
s.addNotes("60 s. Walk left to right: wearables and edge gateway in the home, HTTPS with per-device keys, cloud API with quality, ML, thresholds, alerts, auth and audit, then the dashboard. Comparison 2 in the report: edge vs cloud; chose hybrid.");

// 5 data quality
s = content("Design", "Sensor fault or deterioration? The data-quality layer");
const qs = [["VALID / LATE", "classified by ML; late data flagged", C.accent4], ["MISSING", "never classified; only present vitals checked against hard limits", C.accent3], ["SUSPECT ARTEFACT", "spike or flatline; confirmed if the change persists", C.accent3], ["INVALID", "physically impossible; never classified", C.accent2]];
qs.forEach((q, i) => { const y = 1.5 + i * 1.3; card(s, 0.6, y, 6.4, 1.1); s.addShape(pres.shapes.OVAL, { x: 0.85, y: y + 0.3, w: 0.5, h: 0.5, fill: { color: q[2] } }); txt(s, q[0], { x: 1.6, y: y + 0.15, w: 5.2, h: 0.4, fontSize: 17, bold: true, color: C.text2 }); txt(s, q[1], { x: 1.6, y: y + 0.55, w: 5.2, h: 0.45, fontSize: 13 }); });
stat(s, 7.4, 1.5, 2.6, "100 %", "of missing, dropout and impossible values caught", C.accent4);
stat(s, 10.2, 1.5, 2.5, "0.2 %", "of genuine Critical readings mistaken for faults");
stat(s, 7.4, 3.6, 2.6, "99.5 %", "of flagged readings really were faults", C.accent4);
stat(s, 10.2, 3.6, 2.5, "56 %", "flatline recall: the weakest fault type", C.accent2);
txt(s, "Measured against injected-fault ground truth on 230,400 synthetic readings.", { x: 7.4, y: 5.75, w: 5.3, h: 0.6, fontSize: 13, italic: true, color: C.accent5 });
s.addNotes("45 s. Key design rule: missing data is never classified Critical. A sudden SpO2 drop is held as a suspected probe slip until the next reading confirms it. An early version wrongly flagged 5.7 % of real Critical readings; fixed with patient-aware tolerance for atrial fibrillation.");

// 6 ML method
pres.addSection({ title: "Machine learning" });
s = content("Machine learning", "Machine learning without fooling ourselves");
const steps = [["Latent labels", "Labels come from the simulated hidden state, not thresholds on noisy readings"], ["33 features", "Delta from personal baseline, rolling mean, 10-reading trend, variability, context"], ["Split by patient", "56 train / 12 validation / 12 test patients: no leakage"], ["Pre-set criteria", "Critical recall ≥ 0.95, then macro-F1, precision, explainability, cost"], ["Test once", "Selection on validation; test used only for reporting"]];
steps.forEach((p, i) => { const x = 0.6 + i * 2.5; card(s, x, 1.7, 2.3, 3.6); txt(s, String(i + 1), { x: x + 0.2, y: 1.9, w: 1, h: 0.7, fontSize: 32, bold: true, color: C.accent1, fontFace: "Cambria" }); txt(s, p[0], { x: x + 0.2, y: 2.65, w: 1.95, h: 0.5, fontSize: 17, bold: true, color: C.text2 }); txt(s, p[1], { x: x + 0.2, y: 3.2, w: 1.95, h: 2.0, fontSize: 13 }); });
txt(s, "Candidates: Logistic Regression · Decision Tree · Random Forest · Histogram Gradient Boosting · adapted-NEWS2 rules baseline · Isolation Forest (unsupervised)", { x: 0.6, y: 5.65, w: 12.1, h: 0.8, fontSize: 15, color: C.text2 });
s.addNotes("45 s. Comparison 1 in the report: ML approaches. The biggest risk with synthetic data is circular ML: if labels come from thresholds the model just learns the thresholds. Labels come from the latent episode level, with benign confounders like exercise and meals.");

// 7 results chart
s = content("Machine learning", "Results on 12 unseen patients");
const names = ["Rules (NEWS2-adapted)", "Logistic reg.", "Decision tree", "Random forest", "Gradient boosting"];
s.addChart(pres.charts.BAR, [{ name: "Macro F1", labels: names, values: [0.573, 0.610, 0.886, 0.939, 0.936] }, { name: "Critical recall", labels: names, values: [0.342, 0.940, 0.962, 0.936, 0.926] }, { name: "Critical precision", labels: names, values: [0.965, 0.466, 0.856, 0.936, 0.936] }],
  { x: 0.6, y: 1.35, w: 8.2, h: 5.4, barDir: "col", barGrouping: "clustered", chartColors: [HEX.accent1, HEX.accent2, HEX.accent6], valAxisMaxVal: 1, valAxisMinVal: 0, valAxisLabelFormatCode: "0.0", showValue: true, dataLabelFormatCode: "0.00", dataLabelFontSize: 9, dataLabelPosition: "outEnd", dataLabelColor: HEX.dk1, dataLabelFontFace: "+mn-lt", showLegend: true, legendPos: "b", legendFontSize: 12, legendFontFace: "+mn-lt", catAxisLabelFontSize: 11, catAxisLabelFontFace: "+mn-lt", valAxisLabelFontSize: 10, valAxisLabelFontFace: "+mn-lt", catAxisLabelColor: HEX.dk1, valAxisLabelColor: HEX.accent5, valGridLine: { color: "E3E8EC", size: 0.5 }, catGridLine: { style: "none" }, showTitle: true, title: "Test set (33,094 readings)", titleFontSize: 13, titleFontFace: "+mn-lt", titleColor: HEX.dk2 });
card(s, 9.1, 1.35, 3.6, 5.4);
txt(s, "Deployed: gradient boosting", { x: 9.35, y: 1.55, w: 3.1, h: 0.8, fontSize: 18, bold: true, color: C.text2, fontFace: "Cambria" });
bullets(s, ["Tied with random forest (CV 0.940 vs 0.939 macro-F1)", "34× smaller (1 MB) and 17× faster (1.9 ms)", "Rules miss 66 % of Critical readings", "Honest gap: test Critical recall 0.926 < 0.95 target"], { x: 9.35, y: 2.45, w: 3.1, h: 4.2, fontSize: 14 });
s.addNotes("60 s. Selection was made on validation by pre-registered criteria. HGB and RF are statistically tied; HGB wins on size and speed, which matters for edge and sustainability. Be upfront that reading-level Critical recall on test is 0.926, below target; next slide shows alert-level results.");

// 8 confusion
s = content("Machine learning", "Errors stay between neighbouring severity levels");
s.addImage({ path: R + "ml/reports/figures/confusion_HistGradientBoosting.png", x: 0.6, y: 1.4, w: 5.2, h: 4.52 });
s.addImage({ path: R + "ml/reports/figures/confusion_Rules_NEWS2_adapted.png", x: 6.0, y: 1.4, w: 5.2, h: 4.52 });
txt(s, "Gradient boosting: no Critical called Normal, no Normal called Critical", { x: 0.6, y: 6.05, w: 5.2, h: 0.7, fontSize: 14, bold: true, color: C.accent4 });
txt(s, "Rules: 63 Critical readings called Normal", { x: 6.0, y: 6.05, w: 5.2, h: 0.7, fontSize: 14, bold: true, color: C.accent2 });
s.addNotes("30 s. Point at the empty corners of the left matrix: every model error is between adjacent levels, which is clinically tolerable. Top features are deltas from the patient's own baseline: personalisation is what beats the population thresholds.");

// 9 alerts
pres.addSection({ title: "Alerts" });
s = content("Alerts", "What clinicians actually receive");
const hdr = ["Policy (test patients replayed)", "Critical episodes", "Median delay", "False alerts / day", "Alerts on faulty data"].map(t => ({ text: t, options: { bold: true, color: HEX.lt1, fill: { color: HEX.dk2 } } }));
const rows = [["Rules only", "10 / 20", "5 min", "0.00", "0"], ["ML only", "20 / 20", "2 min", "0.00", "0"], ["Deployed: ML + thresholds + hard limits", "20 / 20", "0 min", "0.83", "0"], ["Deployed, persistence 1", "20 / 20", "0 min", "2.17", "0"], ["Deployed, persistence 3", "20 / 20", "2 min", "0.58", "0"]];
s.addTable([hdr, ...rows.map((r, i) => r.map(c => ({ text: c, options: { bold: i == 2, fill: { color: i == 2 ? "E2F0F2" : HEX.lt1 } } })))], { x: 0.6, y: 1.45, w: 8.4, colW: [3.4, 1.4, 1.2, 1.3, 1.1], fontSize: 13, color: HEX.dk1, border: { type: "solid", pt: 0.5, color: "C9D3DF" }, rowH: 0.5, fontFace: "Calibri" });
card(s, 9.3, 1.45, 3.4, 5.3);
txt(s, "Alert policy", { x: 9.55, y: 1.65, w: 3, h: 0.45, fontSize: 18, bold: true, color: C.text2, fontFace: "Cambria" });
bullets(s, ["2 consecutive readings, unless a hard safety limit is breached", "One open alert per patient, enforced by a database index", "Warning escalates to Critical", "Cooldown suppresses repeat warnings, never Critical", "Technical alerts kept separate from clinical"], { x: 9.55, y: 2.2, w: 2.95, h: 4.4, fontSize: 13 });
txt(s, "Only 20 Critical episodes in 24 patient-days: a small sample, so read 100 % with caution.", { x: 0.6, y: 4.75, w: 8.4, h: 0.6, fontSize: 13, italic: true, color: C.accent5 });
s.addNotes("60 s. This is the trade-off table. ML alone: perfect episode detection, no false alerts, 2 minutes later. Adding thresholds gives earlier detection at 0.83 false alerts per patient-day; clinicians tune thresholds per patient to reduce that. No policy alerted on faulty data.");

// 10 demo
pres.addSection({ title: "Demonstration" });
s = content("Demonstration", "Live demonstration (about 4 minutes)");
const demo = [["0:00", "Sign in as Dr Okafor: overview, only own patients"], ["0:20", "SV-0002 acute respiratory → CRITICAL alert, explanation, trend"], ["1:30", "SpO₂ probe-slip artefact → flagged, no alert"], ["1:50", "Sensor dropout → technical alert, not clinical"], ["2:30", "Network outage → edge buffers, replays as LATE"], ["3:10", "Acknowledge alert with a note; audit log; access denied as another clinician"]];
demo.forEach((d, i) => { const y = 1.45 + i * 0.88; s.addShape(pres.shapes.OVAL, { x: 0.6, y: y + 0.08, w: 0.55, h: 0.55, fill: { color: i == 1 ? C.accent2 : C.accent1 } }); txt(s, d[0], { x: 1.3, y: y + 0.12, w: 0.9, h: 0.45, fontSize: 15, bold: true, color: C.text2 }); txt(s, d[1], { x: 2.2, y: y + 0.12, w: 4.6, h: 0.7, fontSize: 14 }); });
s.addImage({ path: R + "docs/evidence/screenshots/B1_critical_overview.png", x: 7.1, y: 1.45, w: 5.6, h: 3.5, sizing: { type: "cover", w: 5.6, h: 3.5 } });
txt(s, "Backup: recorded screenshots from the 6 Nov run if the live system fails", { x: 7.1, y: 5.1, w: 5.6, h: 0.6, fontSize: 12, italic: true, color: C.accent5 });
s.addNotes("Switch to the browser. Follow docs/presentation/demo_script.md. Start the stack 15 minutes before. Use the Simulator control page to trigger events on cue rather than relying on the scripted timeline. Fallback: screenshots in docs/evidence/screenshots.");

// 11 dashboard screenshot
s = content("Demonstration", "Explainable decisions on the patient detail view");
s.addImage({ path: R + "docs/evidence/screenshots/B1_critical_patient_SV-0002.png", x: 0.6, y: 1.3, w: 8.4, h: 5.5, sizing: { type: "crop", x: 0, y: 0, w: 8.4, h: 5.5 } });
bullets(s, ["Vitals against the patient's own baseline", "\"Why flagged?\": thresholds plus model drivers with trends", "Trends break across data gaps; sensor issues shown as grey crosses", "Decision support: the clinician decides"], { x: 9.3, y: 1.5, w: 3.4, h: 5, fontSize: 15 });
s.addNotes("30 s, if not shown live. Explainability via occlusion: how much P(critical) falls if each vital is reset to baseline.");

// 12 security & ethics
pres.addSection({ title: "Responsibility" });
s = content("Responsibility", "Security, privacy, ethics and sustainability");
const quad = [["Security", ["JWT + Argon2id, lockout after 5 failures", "Object-level access in one function; 14 security tests", "Per-device keys; append-only audit log"]], ["Privacy (UK GDPR)", ["No real data; synthetic identities only", "Data minimisation: 5 vitals, glucose only if diabetic", "Retention policy and DPIA needed before any pilot"]], ["Ethics", ["Generator has no skin-tone or sensor bias, so fairness is untested", "Recall-first Critical; humans acknowledge and resolve", "Not a medical device (MHRA)"]], ["Sustainability & society", ["Chosen model: 17× less CPU per prediction", "CPU-only training in 7 minutes", "Digital exclusion risk for older and poorer patients"]]];
quad.forEach((q, i) => { const x = 0.6 + (i % 2) * 6.15, y = 1.4 + Math.floor(i / 2) * 2.75; card(s, x, y, 5.95, 2.55); txt(s, q[0], { x: x + 0.3, y: y + 0.2, w: 5.4, h: 0.45, fontSize: 18, bold: true, color: C.text2, fontFace: "Cambria" }); bullets(s, q[1], { x: x + 0.3, y: y + 0.75, w: 5.4, h: 1.75, fontSize: 14, paraSpaceAfter: 4 }); });
s.addNotes("60 s. Emphasise honest limits: synthetic data cannot reveal real-world bias such as pulse-oximeter inaccuracy on darker skin (Sjoding et al., 2020). Human oversight is built in.");

// 13 limitations
s = content("Responsibility", "Limitations and next steps");
card(s, 0.6, 1.4, 5.95, 5.35); card(s, 6.75, 1.4, 5.95, 5.35);
txt(s, "Limitations", { x: 0.9, y: 1.6, w: 5.4, h: 0.45, fontSize: 18, bold: true, color: C.accent2, fontFace: "Cambria" });
bullets(s, ["Synthetic data tests the engineering, not clinical value", "Test Critical recall 0.926; hypoglycaemia 0.77", "Outage vs device-off indistinguishable to the cloud", "Docker images not built in the dev sandbox (registry blocked)", "No TLS, MQTT or retention job in the prototype"], { x: 0.9, y: 2.2, w: 5.4, h: 4.4, fontSize: 14 });
txt(s, "Next steps", { x: 7.05, y: 1.6, w: 5.4, h: 0.45, fontSize: 18, bold: true, color: C.accent4, fontFace: "Cambria" });
bullets(s, ["Validate on real or credentialed data with clinicians", "Calibrated probabilities; dedicated hypoglycaemia model", "MQTT transport; compressed model at the edge", "TLS, token revocation, per-device certificates", "Usability testing with clinicians and patients"], { x: 7.05, y: 2.2, w: 5.4, h: 4.4, fontSize: 14 });
s.addNotes("45 s. Be candid; the marking rubric rewards critical evaluation.");

// 14 conclusion
pres.addSection({ title: "Close" });
s = pres.addSlide({ masterName: "DARK", sectionTitle: "Close" });
s.addText("Personalised ML beats thresholds, if the data pipeline is honest", { placeholder: "title" });
s.addText("Working system · 72/72 tests · 8/8 end-to-end checks · 20/20 Critical episodes detected on synthetic test patients\nNext: real data, clinical validation, and attention to who could be left behind", { placeholder: "body" });
s.addNotes("20 s. Thank the audience; invite questions.");

pres.writeFile({ fileName: "Smart_Vitals_Presentation.pptx" }).then(async f => { await applyTheme(f, THEME); console.log("ok", f); });
