from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st
from components import api
from components.charts import readings_frame, vitals_figure
from components.ui import QUALITY_TEXT, VITALS, ago, chip, class_badge, esc, fmt_time, fmt_value, footer, risk_badge, show_error

st.title("Patient detail")

try:
    patients = api.get("/patients")
except api.ApiError as exc:
    show_error(exc)
    st.stop()
if not patients:
    st.info("No accessible patients.")
    st.stop()
ids = [p["id"] for p in patients]
labels = {p["id"]: f"{p['mrn']} — {p['synthetic_name']} ({p['risk_category']})" for p in patients}
current = st.session_state.get("selected_patient")
idx = ids.index(current) if current in ids else 0
c1, c2 = st.columns([2, 1])
pid = c1.selectbox("Patient", ids, index=idx, format_func=lambda i: labels[i])
st.session_state["selected_patient"] = pid
window = c2.radio("Time range", ["15 min", "1 hour", "6 hours", "24 hours", "7 days"], index=1, horizontal=True)
span = {"15 min": timedelta(minutes=15), "1 hour": timedelta(hours=1), "6 hours": timedelta(hours=6), "24 hours": timedelta(hours=24), "7 days": timedelta(days=7)}[window]


@st.fragment(run_every=st.session_state.get("refresh_seconds", 5))
def detail() -> None:
    try:
        p = api.get(f"/patients/{pid}")
        now = datetime.now(timezone.utc)
        rows = api.get(f"/patients/{pid}/readings", **{"from": (now - span).isoformat(), "to": (now + timedelta(minutes=1)).isoformat(), "limit": 10000})
        thresholds = {t["vital"]: t for t in api.get(f"/patients/{pid}/thresholds")}
        alerts = api.get("/alerts", patient_id=pid, limit=100)
    except api.ApiError as exc:
        show_error(exc)
        return

    lt = p["latest"] or {}
    cls = lt.get("classification")
    active_crit = [a for a in alerts if a["status"] != "RESOLVED" and a["alert_type"] == "CLINICAL" and a["severity"] == "CRITICAL"]
    if active_crit:
        st.markdown(f'<div class="sv-banner">🚨 ACTIVE CRITICAL ALERT — {esc(active_crit[0]["message"])}</div>', unsafe_allow_html=True)

    h1, h2, h3 = st.columns([1.6, 1.2, 1.2])
    with h1:
        st.markdown(f"### {esc(p['synthetic_name'])} <span class='sv-muted'>{esc(p['mrn'])} · {p['age']}y · {esc(p['sex'] or '')}</span>", unsafe_allow_html=True)
        st.markdown(f"{risk_badge(p['risk_category'])} <span class='sv-muted'>score {p['risk_score']}</span> &nbsp; {''.join(chip(c) for c in p['condition_codes'])}", unsafe_allow_html=True)
        st.caption(p.get("history_notes") or "")
    with h2:
        clin = (p["assigned_clinician"] or {}).get("full_name", "Unassigned")
        st.markdown(f"**Assigned clinician:** {clin}  \n**Monitoring:** {p['monitoring_status']} · every {p['interval_seconds']}s" + (" · glucose on" if p["glucose_enabled"] else ""))
        st.markdown(f"**Device:** `{p['device_serial']}` — **{p['device_status']}** · battery {fmt_value(round(p['battery_pct']) if p['battery_pct'] is not None else None, '%')} · last seen {ago(p['device_last_seen_at'])}")
    with h3:
        st.markdown(f"**Current classification:** {class_badge(cls)}", unsafe_allow_html=True)
        st.markdown(f"<span class='sv-muted'>Source: {(lt.get('source') or '—').replace('_', ' ').title()} · data: {QUALITY_TEXT.get(lt.get('quality_status'), 'no data')} · {fmt_time(lt.get('measured_at'), True)}</span>", unsafe_allow_html=True)
        probs = lt.get("probabilities") or {}
        if probs:
            st.markdown(f"<span class='sv-muted'>Model probabilities — N {probs.get('NORMAL', 0):.2f} · W {probs.get('WARNING', 0):.2f} · C {probs.get('CRITICAL', 0):.2f}</span>", unsafe_allow_html=True)
        if lt.get("anomaly_flag"):
            st.markdown("<span class='sv-chip'>Unusual pattern for this patient (anomaly detector)</span>", unsafe_allow_html=True)

    vit = [v for v in VITALS if p["glucose_enabled"] or v[0] != "glucose_mg_dl"]
    cols = st.columns(len(vit))
    base = p["baseline"]
    for col, (key, label, unit, code) in zip(cols, vit):
        val = lt.get(key)
        breach = (lt.get("threshold_breaches") or {}).get(key)
        colour = {"CRITICAL": "#c0132b", "WARNING": "#b35c00"}.get(breach, "#1d2733")
        b = base.get(key)
        col.markdown(
            f"<div class='sv-card'><div class='sv-vlabel'>{label}</div><div class='sv-vital' style='color:{colour}'>{fmt_value(val, unit)}</div>"
            f"<div class='sv-muted'>baseline {fmt_value(round(b, 1) if b is not None else None, '')}{' · ' + breach.lower() + ' threshold' if breach else ''}</div></div>",
            unsafe_allow_html=True,
        )
    expl = lt.get("explanation") or []
    if cls in ("WARNING", "CRITICAL"):
        with st.container(border=True):
            st.markdown("**Why was this reading flagged?**")
            lines = []
            for v, lvl in (lt.get("threshold_breaches") or {}).items():
                lines.append(f"- Patient threshold breached: **{v.replace('_', ' ')}** ({lvl.lower()} band)")
            for e in expl:
                trend = e["trend_per_step"]
                lines.append(f"- Model driver: **{e['label']}** = {e['value']:g} (baseline {e['baseline'] if e['baseline'] is not None else '—'}; trend {trend:+.2f}/reading) — resetting it to baseline lowers P({cls.lower()}) by {e['contribution']:.2f}")
            st.markdown("\n".join(lines) or "- Classified by the model from the combined pattern of readings.")
            st.caption("Decision support only: the clinician makes the clinical judgement. Model drivers are found by resetting each vital to the patient's own baseline and measuring how much the model's probability falls (occlusion explanation).")

    df = readings_frame(rows)
    st.subheader(f"Trends — last {window}")
    if df.empty:
        st.info("No readings in this time range.")
    else:
        st.plotly_chart(vitals_figure(df, thresholds, p["glucose_enabled"], alerts), use_container_width=True, key="trend_chart")
        q = df["quality_status"].value_counts().to_dict()
        c = df["classification"].value_counts().to_dict()
        st.caption(
            f"{len(df)} readings · quality: " + ", ".join(f"{QUALITY_TEXT.get(k, k)} {v}" for k, v in q.items())
            + " · classifications: " + ", ".join(f"{k} {v}" for k, v in c.items())
            + ". Grey crosses = sensor problems (not classified); lines break across data gaps; dashed lines = this patient's thresholds."
        )

    t1, t2 = st.tabs(["Previous alerts", "Reading log"])
    with t1:
        if not alerts:
            st.caption("No alerts for this patient.")
        else:
            st.dataframe(
                pd.DataFrame(
                    [
                        {"First seen": fmt_time(a["first_seen_at"], True), "Type": a["alert_type"], "Severity": a["severity"], "Status": a["status"], "Occurrences": a["occurrence_count"], "Message": a["message"], "Resolved by": a["resolved_by_name"] or ""}
                        for a in alerts
                    ]
                ),
                hide_index=True,
                use_container_width=True,
            )
    with t2:
        if not df.empty:
            log = df.sort_values("measured_at", ascending=False).head(200).copy()
            log["Time"] = log["measured_at"].dt.strftime("%d %b %H:%M:%S")
            log["Data quality"] = log["quality_status"].map(lambda s: QUALITY_TEXT.get(s, s))
            show = log[["Time", "heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature_c"] + (["glucose_mg_dl"] if p["glucose_enabled"] else []) + ["Data quality", "classification", "source"]]
            st.dataframe(show.rename(columns={"heart_rate": "HR", "spo2": "SpO₂", "systolic_bp": "SBP", "diastolic_bp": "DBP", "temperature_c": "Temp", "glucose_mg_dl": "Glucose", "classification": "Class", "source": "Source"}), hide_index=True, use_container_width=True)
            st.download_button("Download readings (CSV)", df.to_csv(index=False).encode(), file_name=f"{p['mrn']}_readings_synthetic.csv", mime="text/csv")


detail()
footer()
