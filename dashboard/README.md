# Clinician dashboard (Streamlit + Plotly)
`app.py` (login, role-based navigation) · `views/` overview, patients, patient_detail, alerts, configuration, admin, demo_control, my_health (patient portal) · `components/` api client, ui helpers, charts. Holds no business logic: every request uses the user's JWT and the API enforces access control. Run: `cd dashboard && streamlit run app.py`.
