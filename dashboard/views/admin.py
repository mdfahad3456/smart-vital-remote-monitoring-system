from __future__ import annotations

import pandas as pd
import streamlit as st
from components import api
from components.ui import fmt_time, footer, show_error

st.title("Administration")
if st.session_state.get("role") != "ADMIN":
    st.error("Administrators only.")
    st.stop()

t1, t2, t3, t4 = st.tabs(["Clinicians", "Patients & assignment", "Audit log", "ML model"])

with t1:
    try:
        clinicians = api.get("/clinicians")
    except api.ApiError as exc:
        show_error(exc)
        clinicians = []
    st.dataframe(pd.DataFrame(clinicians).drop(columns=["id", "user_id"], errors="ignore"), hide_index=True, use_container_width=True)
    c1, c2 = st.columns(2)
    with c1, st.form("new_clinician", clear_on_submit=True):
        st.markdown("**Add clinician**")
        u = st.text_input("Username")
        n = st.text_input("Full name")
        sp = st.text_input("Specialty")
        pw = st.text_input("Initial password (at least 10 characters, with upper case, lower case and a digit)", type="password")
        if st.form_submit_button("Create clinician"):
            try:
                api.post("/clinicians", {"username": u, "full_name": n, "specialty": sp or None, "password": pw})
                st.success(f"Clinician {u} created.")
                st.rerun()
            except api.ApiError as exc:
                show_error(exc)
    with c2, st.form("toggle_clinician"):
        st.markdown("**Activate / deactivate clinician**")
        opts = {c["id"]: f"{c['full_name']} ({c['username']}), {'active' if c['is_active'] else 'inactive'}" for c in clinicians}
        cid = st.selectbox("Clinician", list(opts), format_func=lambda i: opts[i]) if opts else None
        active = st.toggle("Active", value=True)
        if st.form_submit_button("Apply") and cid:
            try:
                api.patch(f"/clinicians/{cid}", {"is_active": active})
                st.success("Updated.")
                st.rerun()
            except api.ApiError as exc:
                show_error(exc)

with t2:
    try:
        patients = api.get("/patients")
        clinicians = api.get("/clinicians")
    except api.ApiError as exc:
        show_error(exc)
        patients, clinicians = [], []
    copts = {c["id"]: c["full_name"] for c in clinicians if c["is_active"]}
    c1, c2 = st.columns(2)
    with c1, st.form("assign"):
        st.markdown("**Assign patient to clinician**")
        popts = {p["id"]: f"{p['mrn']}: {p['synthetic_name']} (now: {(p['assigned_clinician'] or {}).get('full_name', 'unassigned')})" for p in patients}
        pid = st.selectbox("Patient", list(popts), format_func=lambda i: popts[i]) if popts else None
        cid = st.selectbox("Clinician", list(copts), format_func=lambda i: copts[i]) if copts else None
        if st.form_submit_button("Assign") and pid and cid:
            try:
                api.put(f"/patients/{pid}/assignment", {"clinician_id": cid})
                st.success("Assignment updated (audit-logged). The previous clinician loses access immediately.")
                st.rerun()
            except api.ApiError as exc:
                show_error(exc)
    with c2, st.form("new_patient", clear_on_submit=True):
        st.markdown("**Register synthetic patient**")
        name = st.text_input("Synthetic name")
        a1, a2, a3 = st.columns(3)
        age = a1.number_input("Age", 18, 120, 60)
        sex = a2.selectbox("Sex", ["F", "M", "X"])
        adm = a3.number_input("Admissions (12 m)", 0, 50, 0)
        conds = st.multiselect("Chronic conditions", ["HTN", "T2DM", "T1DM", "AF"], help="HTN = hypertension, T2DM/T1DM = diabetes, AF = cardiac arrhythmia")
        clin = st.selectbox("Assigned clinician", list(copts), format_func=lambda i: copts[i]) if copts else None
        st.markdown("**Enrolment baseline vitals** (optional)")
        b1, b2, b3 = st.columns(3)
        b_hr = b1.number_input("Heart rate (bpm)", 20.0, 250.0, value=None, step=1.0)
        b_spo2 = b2.number_input("SpO₂ (%)", 50.0, 100.0, value=None, step=1.0)
        b_temp = b3.number_input("Temperature (°C)", 30.0, 43.0, value=None, step=0.1)
        b4, b5, b6 = st.columns(3)
        b_sbp = b4.number_input("Systolic BP (mmHg)", 50.0, 260.0, value=None, step=1.0)
        b_dbp = b5.number_input("Diastolic BP (mmHg)", 25.0, 160.0, value=None, step=1.0)
        b_glu = b6.number_input("Glucose (mg/dL, diabetic only)", 20.0, 600.0, value=None, step=1.0)
        st.caption(
            "Risk category is calculated automatically from conditions, age and admissions. "
            "Any baseline left empty is enrolled automatically from the patient's first 30 valid readings."
        )
        if st.form_submit_button("Create patient"):
            baseline = {
                k: v
                for k, v in {"heart_rate": b_hr, "spo2": b_spo2, "systolic_bp": b_sbp, "diastolic_bp": b_dbp, "temperature_c": b_temp, "glucose_mg_dl": b_glu}.items()
                if v is not None
            }
            try:
                res = api.post("/patients", {"synthetic_name": name, "age": int(age), "sex": sex, "condition_codes": conds, "prior_admissions_12m": int(adm), "assigned_clinician_id": clin, "baseline": baseline})
                st.success(f"Created {res['mrn']} with risk {res['risk_category']} (score {res['risk_score']}). Device {res['device_serial']} provisioning key (shown once): `{res['device_key']}`")
            except api.ApiError as exc:
                show_error(exc)

with t3:
    c1, c2 = st.columns(2)
    outcome = c1.selectbox("Outcome", ["All", "SUCCESS", "DENIED", "ERROR"])
    action = c2.text_input("Action (exact, e.g. LOGIN_FAILED, ACCESS_DENIED_PATIENT, THRESHOLDS_UPDATED)")
    try:
        logs = api.get("/audit-logs", outcome=None if outcome == "All" else outcome, action=action or None, limit=500)
        df = pd.DataFrame(logs)
        if not df.empty:
            df["created_at"] = df["created_at"].map(lambda v: fmt_time(v, True))
            st.dataframe(df[["created_at", "username", "action", "outcome", "resource_type", "resource_id", "ip_address", "details"]], hide_index=True, use_container_width=True)
        st.caption("Append-only audit trail supporting UK GDPR accountability: logins, access denials, record views and configuration changes.")
    except api.ApiError as exc:
        show_error(exc)

with t4:
    try:
        info = api.get("/model/info")
    except api.ApiError as exc:
        show_error(exc)
        info = None
    if info:
        if info["fallback_mode"]:
            st.warning("Model not loaded: the system is classifying with the rule-based fallback.")
        st.markdown(f"**Model:** `{info['version']}` ({info['algorithm']}), {info['feature_count']} features, critical decision threshold {info['critical_threshold']}, anomaly detector {'loaded' if info['anomaly_detector_loaded'] else 'not loaded'}")
        meta = info.get("metadata") or {}
        tm = meta.get("test_metrics") or {}
        if tm:
            st.markdown(f"Held-out test patients (synthetic): accuracy **{tm['accuracy']:.3f}**, macro F1 **{tm['macro_f1']:.3f}**")
            st.dataframe(pd.DataFrame(tm["per_class"]).T, use_container_width=True)
            st.markdown("Confusion matrix (rows = actual, columns = predicted: Normal, Warning, Critical)")
            st.dataframe(pd.DataFrame(tm["confusion_matrix"], index=["NORMAL", "WARNING", "CRITICAL"], columns=["NORMAL", "WARNING", "CRITICAL"]), use_container_width=True)
        st.caption(f"Trained {meta.get('trained_at', '-')} on synthetic data ({(meta.get('dataset') or {}).get('patients', '?')} patients). See ml/reports/ for the full evaluation.")
footer()
