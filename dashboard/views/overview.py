from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st
from components import api
from components.ui import CLASS_COLOURS, QUALITY_TEXT, ago, bp, chip, class_badge, esc, fmt_time, fmt_value, footer, risk_badge, show_error

st.title("Overview")
REFRESH = st.session_state.get("refresh_seconds", 5)


@st.fragment(run_every=REFRESH)
def live() -> None:
    try:
        s = api.get("/dashboard/summary")
        patients = api.get("/patients")
    except api.ApiError as exc:
        show_error(exc)
        return
    crit = [p for p in patients if any(a["alert_type"] == "CLINICAL" and a["severity"] == "CRITICAL" for a in p["open_alerts"])]
    if crit:
        names = ", ".join(f"{esc(p['synthetic_name'])} ({esc(p['mrn'])})" for p in crit)
        st.markdown(f'<div class="sv-banner">🚨 {len(crit)} ACTIVE CRITICAL ALERT{"S" if len(crit) > 1 else ""}: {names}</div>', unsafe_allow_html=True)

    c = st.columns(8)
    c[0].metric("Total patients", s["total_patients"])
    c[1].metric("Low risk", s["risk_counts"]["LOW"])
    c[2].metric("Medium risk", s["risk_counts"]["MEDIUM"])
    c[3].metric("High risk", s["risk_counts"]["HIGH"])
    c[4].metric("🔴 Critical alerts", s["active_critical_alerts"])
    c[5].metric("🟠 Warning alerts", s["active_warning_alerts"])
    c[6].metric("⚙️ Technical alerts", s["active_technical_alerts"])
    c[7].metric("Devices online", f"{s['devices_online']}/{s['devices_online'] + s['devices_offline']}" if (s['devices_online'] + s['devices_offline']) else "0")
    cl = s["classification_counts_last_hour"]
    st.caption(f"Last hour: {s['readings_last_hour']} readings ingested · classifications — Normal {cl['NORMAL']}, Warning {cl['WARNING']}, Critical {cl['CRITICAL']} · auto-refresh every {REFRESH}s · updated {fmt_time(datetime.now(timezone.utc))}")

    left, right = st.columns([2.2, 1])
    with left:
        st.subheader("Patient status board")
        order = {"CRITICAL": 0, "WARNING": 1, None: 2, "NORMAL": 3}
        patients.sort(key=lambda p: (order.get((p["latest"] or {}).get("classification"), 2), {"HIGH": 0, "MEDIUM": 1, "LOW": 2}[p["risk_category"]]))
        cols = st.columns(3)
        for i, p in enumerate(patients):
            lt = p["latest"] or {}
            cls = lt.get("classification")
            tech = any(a["alert_type"] == "TECHNICAL" for a in p["open_alerts"])
            kind = {"CRITICAL": "crit", "WARNING": "warn"}.get(cls, "tech" if (tech or p["device_status"] == "OFFLINE") else "norm")
            q = lt.get("quality_status")
            qtxt = "" if q in (None, "VALID") else f'<div class="sv-muted">⚠️ {QUALITY_TEXT.get(q, q)}</div>'
            dev = "🔌 OFFLINE" if p["device_status"] == "OFFLINE" else f"last reading {ago(lt.get('measured_at'))}"
            with cols[i % 3]:
                st.markdown(
                    f'<div class="sv-card {kind}"><b>{esc(p["synthetic_name"])}</b> <span class="sv-muted">{esc(p["mrn"])} · {p["age"]}y</span><br>'
                    f'{class_badge(cls)} {risk_badge(p["risk_category"])}<br>'
                    f'<span class="sv-muted">HR</span> <b>{fmt_value(lt.get("heart_rate"), "")}</b> · <span class="sv-muted">SpO₂</span> <b>{fmt_value(lt.get("spo2"), "%")}</b> · '
                    f'<span class="sv-muted">BP</span> <b>{bp(lt)}</b> · <span class="sv-muted">T</span> <b>{fmt_value(lt.get("temperature_c"), "")}</b>'
                    + (f' · <span class="sv-muted">Glu</span> <b>{fmt_value(lt.get("glucose_mg_dl"), "")}</b>' if lt.get("glucose_mg_dl") is not None else "")
                    + f'<br>{"".join(chip(c) for c in p["condition_codes"])}<span class="sv-muted">{dev}</span>{qtxt}</div>',
                    unsafe_allow_html=True,
                )
                if st.button("Open", key=f"open_{p['id']}", use_container_width=True):
                    st.session_state["selected_patient"] = p["id"]
                    st.switch_page("views/patient_detail.py")
    with right:
        st.subheader("Recent monitoring activity")
        if not s["recent_activity"]:
            st.caption("No alert activity yet.")
        for e in s["recent_activity"]:
            colour = CLASS_COLOURS.get(e["severity"]) if e["alert_type"] == "CLINICAL" else "#5f6b7a"
            st.markdown(
                f'<div class="sv-card" style="border-left:5px solid {colour}"><span class="sv-muted">{fmt_time(e["time"])} · {esc(e["event"])} · {esc(e["alert_type"])} {esc(e["severity"])}</span><br>'
                f'<b>{esc(e["patient_name"])}</b> ({esc(e["patient_mrn"])})<br><span class="sv-muted">{esc(e["message"])}</span></div>',
                unsafe_allow_html=True,
            )


live()
footer()
