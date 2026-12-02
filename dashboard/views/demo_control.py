from __future__ import annotations

import pandas as pd
import streamlit as st
from components import api
from components.ui import footer

st.title("Simulator control (demo tool)")
st.caption(
    "Drives the SIMULATED wearables and edge gateways for the live demonstration. This page talks to the "
    "simulator, not to the clinical API, and would not exist in a real deployment."
)

code, status = api.simulator("GET", "/status")
if code != 200:
    st.error(status.get("detail"))
    st.stop()
pts = status["patients"]
mrns = [p["mrn"] for p in pts]

c1, c2 = st.columns([1, 2])
with c1:
    with st.form("trigger"):
        mrn = st.selectbox("Patient", mrns)
        allowed = next(p["allowed_episodes"] for p in pts if p["mrn"] == mrn)
        action = st.selectbox("Action", ["episode", "fault", "disconnect", "outage", "duplicate", "recover"], format_func=lambda a: {"episode": "Clinical deterioration episode", "fault": "Sensor fault", "disconnect": "Switch device off", "outage": "Network outage (this gateway)", "duplicate": "Re-send last readings (duplicates)", "recover": "End episode"}[a])
        kind = st.selectbox("Episode type", allowed)
        severity = st.radio("Episode severity", ["WARNING", "CRITICAL"], horizontal=True)
        acute = st.checkbox("Acute onset (a few readings)", value=True)
        fault = st.selectbox("Fault type", ["artefact", "invalid", "missing", "dropout", "flatline"])
        vital = st.selectbox("Fault vital", ["spo2", "heart_rate", "systolic_bp", "temperature_c"])
        duration = st.number_input("Fault duration (readings)", 1, 100, 8)
        seconds = st.number_input("Disconnect / outage seconds", 5, 600, 45)
        if st.form_submit_button("Trigger", type="primary"):
            body = {"patient": mrn, "action": action, "kind": kind, "severity": severity, "acute": acute, "fault": fault, "vital": vital, "duration": int(duration), "seconds": int(seconds)}
            c, res = api.simulator("POST", "/trigger", body)
            (st.success if c == 200 else st.error)(res)
    if st.button("Network outage for ALL gateways (30 s)"):
        st.write(api.simulator("POST", "/trigger", {"patient": "all", "action": "outage", "seconds": 30})[1])
with c2:
    df = pd.DataFrame(
        [
            {"MRN": p["mrn"], "Conditions": ", ".join(p["conditions"]), "Interval (s)": p["interval_seconds"], "Episode": p["episode"] or "-", "Edge buffer": p["buffered"], "Network down": p["network_down"], "Device off": p["disconnected"], "Acked": p["stats"]["acked"], "Duplicates": p["stats"]["duplicates_acked"], "Uplink failures": p["stats"]["send_failures"], "Local alerts": p["stats"]["local_alerts"], "Rejected": p["stats"].get("rejected", 0), "Last event": p["last_event"]}
            for p in pts
        ]
    )
    st.dataframe(df, hide_index=True, use_container_width=True)
    if status["timeline"]:
        st.markdown("**Scripted scenario timeline**")
        st.dataframe(pd.DataFrame(status["timeline"]), hide_index=True, use_container_width=True)
    if st.button("Refresh status"):
        st.rerun()
footer()
