from __future__ import annotations

import streamlit as st
from components import api
from components.ui import esc, fmt_time, footer, show_error

st.title("Alerts")
st.caption("Clinical alerts come from Warning/Critical classifications; technical alerts are sensor or connection problems and are never clinical classifications. Duplicate triggers update the open alert instead of creating new ones.")


def card(a: dict, actions: bool) -> None:
    kind = "tech" if a["alert_type"] == "TECHNICAL" else ("crit" if a["severity"] == "CRITICAL" else "warn")
    icon = "⚙️" if kind == "tech" else ("🔴" if kind == "crit" else "🟠")
    vit = a.get("vitals_snapshot") or {}
    vtxt = esc(" · ".join(f"{k.replace('_', ' ')} {v:g}" for k, v in vit.items()))
    st.markdown(
        f'<div class="sv-card {kind}">{icon} <b>{esc(a["alert_type"])} {esc(a["severity"])}</b> — <b>{esc(a["patient_name"])}</b> ({esc(a["patient_mrn"])}) · '
        f'<span class="sv-muted">status {esc(a["status"])} · clinician {esc(a["clinician_name"] or "unassigned")} · first {fmt_time(a["first_seen_at"], True)} · last {fmt_time(a["last_seen_at"])} · ×{a["occurrence_count"]}'
        f'{" · DELAYED DATA" if a["is_delayed_data"] else ""}</span><br>{esc(a["message"])}'
        + (f'<br><span class="sv-muted">Vitals at trigger ({fmt_time(a["measured_at"], True)}): {vtxt}</span>' if vtxt else "")
        + (f'<br><span class="sv-muted">Resolved by {esc(a["resolved_by_name"] or "system")} at {fmt_time(a["resolved_at"], True)}: {esc(a["resolution_note"])}</span>' if a["status"] == "RESOLVED" else "")
        + "</div>",
        unsafe_allow_html=True,
    )
    if actions and a["status"] != "RESOLVED" and st.session_state.get("role") in ("ADMIN", "CLINICIAN"):
        c1, c2, c3 = st.columns([3, 1, 1])
        note = c1.text_input("Note", key=f"note_{a['id']}", placeholder="Action taken / clinical note (optional)", label_visibility="collapsed")
        if a["status"] == "OPEN" and c2.button("Acknowledge", key=f"ack_{a['id']}", use_container_width=True):
            try:
                api.post(f"/alerts/{a['id']}/acknowledge", {"note": note or None})
                st.toast("Alert acknowledged")
                st.rerun()
            except api.ApiError as exc:
                show_error(exc)
        if c3.button("Resolve", key=f"res_{a['id']}", type="primary", use_container_width=True):
            try:
                api.post(f"/alerts/{a['id']}/resolve", {"note": note or None})
                st.toast("Alert resolved")
                st.rerun()
            except api.ApiError as exc:
                show_error(exc)


@st.fragment(run_every=st.session_state.get("refresh_seconds", 5))
def active() -> None:
    try:
        alerts = api.get("/alerts", status="ACTIVE", limit=300)
    except api.ApiError as exc:
        show_error(exc)
        return
    crit = [a for a in alerts if a["alert_type"] == "CLINICAL" and a["severity"] == "CRITICAL"]
    warn = [a for a in alerts if a["alert_type"] == "CLINICAL" and a["severity"] == "WARNING"]
    tech = [a for a in alerts if a["alert_type"] == "TECHNICAL"]
    m = st.columns(3)
    m[0].metric("🔴 Active critical", len(crit))
    m[1].metric("🟠 Active warning", len(warn))
    m[2].metric("⚙️ Active technical", len(tech))
    for title, group in (("Critical alerts", crit), ("Warning alerts", warn), ("Technical alerts (sensor / connection)", tech)):
        st.subheader(title)
        if not group:
            st.caption("None active.")
        for a in group:
            card(a, actions=True)


tab_active, tab_history = st.tabs(["Active", "History"])
with tab_active:
    active()
with tab_history:
    c1, c2, c3 = st.columns(3)
    sev = c1.selectbox("Severity", ["All", "CRITICAL", "WARNING"])
    typ = c2.selectbox("Type", ["All", "CLINICAL", "TECHNICAL"])
    stat = c3.selectbox("Status", ["All", "OPEN", "ACKNOWLEDGED", "RESOLVED"])
    try:
        hist = api.get("/alerts", severity=None if sev == "All" else sev, alert_type=None if typ == "All" else typ, status=None if stat == "All" else stat, limit=300)
        st.caption(f"{len(hist)} alert(s), newest first.")
        for a in hist:
            card(a, actions=False)
    except api.ApiError as exc:
        show_error(exc)
footer()
