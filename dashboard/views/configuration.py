from __future__ import annotations

import pandas as pd
import streamlit as st
from components import api
from components.ui import footer, show_error

st.title("Configuration")
st.caption("Patient-specific alert thresholds and monitoring settings. Changes are validated by the API and recorded in the audit log.")

try:
    patients = api.get("/patients")
except api.ApiError as exc:
    show_error(exc)
    st.stop()
if not patients:
    st.info("No accessible patients.")
    st.stop()
ids = [p["id"] for p in patients]
labels = {p["id"]: f"{p['mrn']}: {p['synthetic_name']} ({', '.join(p['condition_codes'])})" for p in patients}
cur = st.session_state.get("selected_patient")
pid = st.selectbox("Patient", ids, index=ids.index(cur) if cur in ids else 0, format_func=lambda i: labels[i])
st.session_state["selected_patient"] = pid

NAMES = {"HR": "Heart rate (bpm)", "SPO2": "SpO₂ (%)", "SBP": "Systolic BP (mmHg)", "DBP": "Diastolic BP (mmHg)", "TEMP": "Temperature (°C)", "GLUCOSE": "Glucose (mg/dL)"}

st.subheader("Alert thresholds")
st.markdown(
    "A value **below the low** or **above the high** bound raises the classification to that level. "
    "Order must be `critical low <= warning low <= warning high <= critical high`. Leave a cell empty for 'not used'. "
    "Absolute hard safety limits (e.g. SpO₂ < 85 %) always apply and cannot be relaxed."
)
try:
    thr = api.get(f"/patients/{pid}/thresholds")
    cfg = api.get(f"/patients/{pid}/monitoring-config")
except api.ApiError as exc:
    show_error(exc)
    st.stop()
df = pd.DataFrame(thr)
df.insert(1, "name", df["vital"].map(NAMES))
df["set_by"] = df["set_by"].fillna("system default")
edit_cols = ["critical_low", "warning_low", "warning_high", "critical_high", "reason"]
edited = st.data_editor(
    df[["vital", "name"] + edit_cols + ["set_by", "updated_at"]],
    disabled=["vital", "name", "set_by", "updated_at"],
    hide_index=True,
    use_container_width=True,
    key=f"thr_{pid}",
    column_config={
        "vital": "Code",
        "name": "Vital sign",
        "critical_low": st.column_config.NumberColumn("Critical low", format="%.1f"),
        "warning_low": st.column_config.NumberColumn("Warning low", format="%.1f"),
        "warning_high": st.column_config.NumberColumn("Warning high", format="%.1f"),
        "critical_high": st.column_config.NumberColumn("Critical high", format="%.1f"),
        "reason": st.column_config.TextColumn("Clinical reason", max_chars=255),
        "set_by": "Set by",
        "updated_at": "Updated",
    },
)
def _row_values(r) -> dict:
    return {k: (None if pd.isna(r[k]) or r[k] == "" else (float(r[k]) if k != "reason" else str(r[k]))) for k in edit_cols}


if st.button("Save thresholds", type="primary"):
    # Send only the rows the clinician actually changed, so untouched vitals keep their
    # "system default" status and the audit log records only real changes.
    original = {r["vital"]: _row_values(r) for _, r in df.iterrows()}
    items = [_row_values(r) | {"vital": r["vital"]} for _, r in edited.iterrows() if _row_values(r) != original[r["vital"]]]
    if not items:
        st.info("No threshold changes to save.")
    else:
        try:
            api.put(f"/patients/{pid}/thresholds", {"thresholds": items})
            st.success(f"Saved {len(items)} changed threshold(s); audit-logged.")
            st.rerun()
        except api.ApiError as exc:
            show_error(exc)

st.subheader("Monitoring configuration")
with st.form(f"cfg_{pid}"):
    c1, c2, c3, c4, c5 = st.columns(5)
    interval = c1.number_input("Sensor interval (s)", 1, 3600, int(cfg["interval_seconds"]), help="How often the wearable sends a reading. The simulator picks up changes within ~30 s.")
    persistence = c2.number_input("Persistence (readings)", 1, 10, int(cfg["persistence_count"]), help="Consecutive Warning/Critical classifications needed before an alert. Hard safety limits bypass this.")
    cooldown = c3.number_input("Warning cooldown (min)", 0, 1440, int(cfg["alert_cooldown_minutes"]), help="After a clinical alert is resolved, new WARNING alerts are suppressed for this long. Critical alerts are never suppressed.")
    hb = c4.number_input("Disconnection timeout (s)", 5, 86400, int(cfg["heartbeat_timeout_seconds"]), help="No readings or heartbeat for this long -> technical 'disconnected' alert.")
    status = c5.selectbox("Status", ["ACTIVE", "PAUSED"], index=0 if cfg["status"] == "ACTIVE" else 1)
    st.caption(f"Glucose monitoring: {'enabled (diabetic patient)' if cfg['glucose_enabled'] else 'not monitored'}, last updated {cfg['updated_at']}")
    if st.form_submit_button("Save monitoring configuration", type="primary"):
        try:
            api.put(f"/patients/{pid}/monitoring-config", {"interval_seconds": int(interval), "persistence_count": int(persistence), "alert_cooldown_minutes": int(cooldown), "heartbeat_timeout_seconds": int(hb), "status": status})
            st.success("Monitoring configuration saved and audit-logged.")
        except api.ApiError as exc:
            show_error(exc)

st.subheader("Display")
st.session_state["refresh_seconds"] = st.select_slider("Dashboard auto-refresh (seconds)", [2, 5, 10, 30, 60], value=st.session_state.get("refresh_seconds", 5))
footer()
