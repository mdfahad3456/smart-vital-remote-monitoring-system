"""Smart Vitals clinician dashboard (Streamlit).

    streamlit run dashboard/app.py

Sign-in is checked by the API; the navigation shown depends on the role in the issued token
(ADMIN, CLINICIAN, PATIENT). The API, not this UI, enforces what each role can see.
"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from components import api  # noqa: E402
from components.ui import DISCLAIMER, setup_page  # noqa: E402

st.set_page_config(page_title="Smart Vitals", page_icon="🩺", layout="wide", initial_sidebar_state="expanded")
setup_page()


def login_view() -> None:
    left, mid, right = st.columns([1, 1.25, 1])
    with mid:
        st.markdown("## 🩺 Smart Vitals")
        st.markdown("**Remote Patient Monitoring — MedLink Community Health Trust (prototype)**")
        st.info(DISCLAIMER)
        h = api.health()
        if h is None:
            st.error(f"Backend API is not reachable at {api.API_URL}.")
        elif h.get("fallback_mode"):
            st.warning("API is running in rule-based FALLBACK mode (ML model not loaded).")
        with st.form("login"):
            username = st.text_input("Username", autocomplete="username")
            password = st.text_input("Password", type="password", autocomplete="current-password")
            ok = st.form_submit_button("Sign in", type="primary", use_container_width=True)
        if ok:
            try:
                tok = api.login(username.strip(), password)
                st.session_state.update(token=tok["access_token"], role=tok["role"], username=tok["username"])
                st.session_state["me"] = api.get("/auth/me")
                st.rerun()
            except api.ApiError as exc:
                st.error(exc.detail if exc.status != 0 else "API unreachable")
        with st.expander("Demo accounts (synthetic environment only)"):
            st.markdown(
                "- Administrator: `admin` / `Admin#2026`\n"
                "- Clinicians: `dr.patel`, `dr.okafor`, `dr.chen` / `Clinician#2026`\n"
                "- Patient portal: `patient.sv0001` / `Patient#2026`\n\n"
                "Change these via environment variables before any shared deployment."
            )


def sidebar() -> None:
    me = st.session_state.get("me") or {}
    with st.sidebar:
        st.markdown("### 🩺 Smart Vitals")
        st.markdown(f"Signed in as **{me.get('full_name') or st.session_state.get('username')}**  \nRole: `{st.session_state.get('role')}`")
        if st.button("Sign out", use_container_width=True):
            st.session_state.clear()
            st.rerun()
        h = api.health()
        if h:
            st.caption(f"API {h['status']} · model `{h.get('model_version') or 'none'}`" + (" · FALLBACK MODE" if h.get("fallback_mode") else ""))
        st.caption(DISCLAIMER)


if "token" not in st.session_state:
    login_view()
    st.stop()

sidebar()
role = st.session_state["role"]
V = Path(__file__).resolve().parent / "views"
if role == "PATIENT":
    pages = [st.Page(V / "my_health.py", title="My readings", icon="💙", default=True)]
else:
    pages = {
        "Monitoring": [
            st.Page(V / "overview.py", title="Overview", icon="📊", default=True),
            st.Page(V / "patients.py", title="Patients", icon="🧑‍⚕️"),
            st.Page(V / "patient_detail.py", title="Patient detail", icon="📈"),
            st.Page(V / "alerts.py", title="Alerts", icon="🚨"),
        ],
        "Settings": [st.Page(V / "configuration.py", title="Configuration", icon="⚙️")],
    }
    if role == "ADMIN":
        pages["Settings"].append(st.Page(V / "admin.py", title="Administration", icon="🛡️"))
    pages["Demo"] = [st.Page(V / "demo_control.py", title="Simulator control", icon="🎛️")]
st.navigation(pages).run()
