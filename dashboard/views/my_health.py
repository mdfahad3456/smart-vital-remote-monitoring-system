from __future__ import annotations

from datetime import datetime, timedelta, timezone

import streamlit as st
from components import api
from components.charts import readings_frame, vitals_figure
from components.ui import VITALS, ago, fmt_value, footer, show_error

st.title("My readings")
st.caption("This view shows only your own synthetic monitoring data. Your care team reviews alerts; if you feel unwell, contact your clinician or emergency services.")

me = st.session_state.get("me") or {}
pid = me.get("patient_id")
if not pid:
    st.error("This account is not linked to a patient record.")
    st.stop()


@st.fragment(run_every=10)
def view() -> None:
    try:
        p = api.get(f"/patients/{pid}")
        now = datetime.now(timezone.utc)
        rows = api.get(f"/patients/{pid}/readings", **{"from": (now - timedelta(hours=6)).isoformat(), "to": (now + timedelta(minutes=1)).isoformat()})
        thr = {t["vital"]: t for t in api.get(f"/patients/{pid}/thresholds")}
    except api.ApiError as exc:
        show_error(exc)
        return
    lt = p["latest"] or {}
    st.markdown(f"**{p['synthetic_name']}** · care team: {(p['assigned_clinician'] or {}).get('full_name', '—')} · device {p['device_status'].lower()} · last reading {ago(lt.get('measured_at'))}")
    vit = [v for v in VITALS if p["glucose_enabled"] or v[0] != "glucose_mg_dl"]
    for col, (k, label, unit, _) in zip(st.columns(len(vit)), vit):
        col.metric(label, fmt_value(lt.get(k), unit))
    df = readings_frame(rows)
    if not df.empty:
        st.plotly_chart(vitals_figure(df, thr, p["glucose_enabled"], None, height_per=120), use_container_width=True)


view()
footer()
