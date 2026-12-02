from __future__ import annotations

import pandas as pd
import streamlit as st
from components import api
from components.ui import QUALITY_TEXT, ago, bp, footer, show_error

st.title("Patients")
st.caption("Only patients you are authorised to see are listed (clinicians: assigned patients; administrators: all).")

f1, f2, f3 = st.columns([1, 1, 2])
risk = f1.selectbox("Risk category", ["All", "HIGH", "MEDIUM", "LOW"])
cls_filter = f2.selectbox("Current classification", ["All", "CRITICAL", "WARNING", "NORMAL", "Not classified"])
search = f3.text_input("Search name / MRN / condition")


@st.fragment(run_every=st.session_state.get("refresh_seconds", 5))
def table() -> None:
    try:
        patients = api.get("/patients", risk=None if risk == "All" else risk)
    except api.ApiError as exc:
        show_error(exc)
        return
    rows = []
    for p in patients:
        lt = p["latest"] or {}
        cls = lt.get("classification") or "Not classified"
        rows.append(
            {
                "id": p["id"],
                "MRN": p["mrn"],
                "Name (synthetic)": p["synthetic_name"],
                "Age": p["age"],
                "Conditions": ", ".join(p["condition_codes"]),
                "Risk": p["risk_category"],
                "Clinician": (p["assigned_clinician"] or {}).get("full_name", "Unassigned"),
                "Classification": cls,
                "HR": lt.get("heart_rate"),
                "SpO₂": lt.get("spo2"),
                "BP": bp(lt),
                "Temp": lt.get("temperature_c"),
                "Glucose": lt.get("glucose_mg_dl"),
                "Data quality": QUALITY_TEXT.get(lt.get("quality_status"), "No data"),
                "Device": p["device_status"],
                "Last reading": ago(lt.get("measured_at")),
                "Open alerts": ", ".join(f"{a['alert_type'][0]}:{a['severity']}" for a in p["open_alerts"]) or "-",
            }
        )
    df = pd.DataFrame(rows)
    if df.empty:
        st.info("No patients.")
        return
    if cls_filter != "All":
        df = df[df["Classification"] == cls_filter]
    if search:
        mask = df.drop(columns=["id"]).astype(str).apply(lambda c: c.str.contains(search, case=False)).any(axis=1)
        df = df[mask]

    def colour(v):
        return {"CRITICAL": "background-color:#fde2e5;color:#8a0d1f;font-weight:600", "WARNING": "background-color:#fff0d9;color:#7a3f00;font-weight:600", "HIGH": "color:#c0132b;font-weight:600", "MEDIUM": "color:#b35c00", "OFFLINE": "color:#c0132b"}.get(v, "")

    view = df.drop(columns=["id"]).reset_index(drop=True)
    event = st.dataframe(
        view.style.map(colour, subset=["Classification", "Risk", "Device"]),
        hide_index=True,
        use_container_width=True,
        on_select="rerun",
        selection_mode="single-row",
        key="patient_table",
        column_config={
            "HR": st.column_config.NumberColumn(format="%d"),
            "SpO₂": st.column_config.NumberColumn(format="%d"),
            "Temp": st.column_config.NumberColumn(format="%.1f"),
            "Glucose": st.column_config.NumberColumn(format="%d"),
            "Age": st.column_config.NumberColumn(format="%d"),
        },
    )
    sel = event.selection.rows if event and event.selection else []
    st.caption(f"{len(df)} patient(s). Select a row to open the patient's detail page.")
    if sel:
        st.session_state["selected_patient"] = df.iloc[sel[0]]["id"]
        st.switch_page("views/patient_detail.py")


table()
footer()
