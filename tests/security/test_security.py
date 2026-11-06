"""Security tests: authentication, password storage, role-based and object-level access control."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from conftest import CRITICAL_VITALS, Feeder, login, patients_of
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_access_token, verify_password
from app.models import User


def test_login_success(client):
    """TC-S01 | Successful authentication | Input: dr.patel with correct password | Expected: 200, bearer JWT, role CLINICIAN"""
    r = client.post("/api/v1/auth/login", json={"username": "dr.patel", "password": "Clinician#2026"})
    assert r.status_code == 200 and r.json()["token_type"] == "bearer" and r.json()["role"] == "CLINICIAN"
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()["username"] == "dr.patel"


def test_invalid_login(client):
    """TC-S02 | Invalid login | Input: wrong password; unknown user | Expected: 401 with the same generic message (no user enumeration)"""
    a = client.post("/api/v1/auth/login", json={"username": "dr.patel", "password": "wrong"})
    b = client.post("/api/v1/auth/login", json={"username": "nobody", "password": "wrong"})
    assert a.status_code == b.status_code == 401 and a.json()["detail"] == b.json()["detail"]


def test_account_lockout(client):
    """TC-S03 | Brute-force protection | Input: 5 wrong passwords, then the correct one | Expected: 423 Locked, even with correct password"""
    for _ in range(5):
        client.post("/api/v1/auth/login", json={"username": "dr.chen", "password": "wrong"})
    assert client.post("/api/v1/auth/login", json={"username": "dr.chen", "password": "Clinician#2026"}).status_code == 423


def test_password_storage(client, db):
    """TC-S04 | Secure password storage | Input: stored hash of seeded users | Expected: Argon2id hash, not plaintext, verifies correctly"""
    u = db.scalars(select(User).where(User.username == "admin")).one()
    assert u.password_hash.startswith("$argon2id$") and "Admin#2026" not in u.password_hash
    assert verify_password("Admin#2026", u.password_hash) and not verify_password("admin", u.password_hash)


def test_protected_endpoints_require_token(client, patel_patient):
    """TC-S05 | Protected API endpoints | Input: requests without token to patients, alerts, dashboard, audit | Expected: 401 for all"""
    for path in ("/api/v1/patients", f"/api/v1/patients/{patel_patient['id']}", "/api/v1/alerts", "/api/v1/dashboard/summary", "/api/v1/audit-logs"):
        assert client.get(path).status_code == 401, path


def test_tampered_and_expired_tokens(client, db):
    """TC-S06 | Token integrity | Input: token signed with wrong key; expired token | Expected: 401 for both"""
    admin = db.scalars(select(User).where(User.username == "admin")).one()
    forged = jwt.encode({"sub": str(admin.id), "role": "ADMIN", "iat": datetime.now(timezone.utc), "exp": datetime.now(timezone.utc) + timedelta(hours=1), "iss": "smartvitals"}, "attacker-key", algorithm="HS256")
    assert client.get("/api/v1/patients", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    s = get_settings()
    expired = jwt.encode({"sub": str(admin.id), "role": "ADMIN", "iat": datetime.now(timezone.utc) - timedelta(hours=2), "exp": datetime.now(timezone.utc) - timedelta(hours=1), "iss": "smartvitals"}, s.jwt_secret, algorithm="HS256")
    assert client.get("/api/v1/patients", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    valid, _ = create_access_token(str(admin.id), "ADMIN")
    assert client.get("/api/v1/patients", headers={"Authorization": f"Bearer {valid}"}).status_code == 200


def test_clinician_sees_only_assigned_patients(client, tokens):
    """TC-S07 | Clinicians only access their assigned patients | Input: each clinician lists patients | Expected: disjoint sets, each only own assignments; admin sees all 12"""
    sets = {}
    for u in ("dr.patel", "dr.okafor", "dr.chen"):
        me = client.get("/api/v1/auth/me", headers=tokens[u]).json()
        ps = patients_of(client, tokens[u])
        assert ps and all(p["assigned_clinician"]["id"] == me["clinician_id"] for p in ps)
        sets[u] = {p["id"] for p in ps}
    assert not (sets["dr.patel"] & sets["dr.okafor"]) and not (sets["dr.patel"] & sets["dr.chen"])
    assert len(patients_of(client, tokens["admin"])) == 12


def test_clinician_cannot_access_other_patient_objects(client, tokens, okafor_patient):
    """TC-S08 | Object-level authorisation on every patient endpoint | Input: Patel requests Okafor's patient detail, readings, latest, thresholds, config, alerts | Expected: 403 for each, denials audit-logged"""
    pid = okafor_patient["id"]
    for path in (f"/{pid}", f"/{pid}/readings", f"/{pid}/latest", f"/{pid}/thresholds", f"/{pid}/monitoring-config"):
        assert client.get(f"/api/v1/patients{path}", headers=tokens["dr.patel"]).status_code == 403, path
    assert client.get("/api/v1/alerts", headers=tokens["dr.patel"], params={"patient_id": pid}).json() == []
    logs = client.get("/api/v1/audit-logs", headers=tokens["admin"], params={"action": "ACCESS_DENIED_PATIENT"}).json()
    assert len(logs) >= 5 and all(l["username"] == "dr.patel" and l["outcome"] == "DENIED" for l in logs)


def test_clinician_cannot_act_on_other_alert(client, tokens, okafor_patient):
    """TC-S09 | Alert actions restricted to the assigned clinician | Input: critical alert on Okafor's patient; Patel tries GET/acknowledge | Expected: 403; Okafor 200"""
    f = Feeder(client, okafor_patient)
    f.send(f.normal(**CRITICAL_VITALS), f.normal(**CRITICAL_VITALS))
    alert = client.get("/api/v1/alerts", headers=tokens["dr.okafor"]).json()[0]
    assert client.get(f"/api/v1/alerts/{alert['id']}", headers=tokens["dr.patel"]).status_code == 403
    assert client.post(f"/api/v1/alerts/{alert['id']}/acknowledge", headers=tokens["dr.patel"], json={}).status_code == 403
    assert client.post(f"/api/v1/alerts/{alert['id']}/acknowledge", headers=tokens["dr.okafor"], json={}).status_code == 200


def test_patient_role_isolation(client, tokens, okafor_patient):
    """TC-S10 | A patient cannot access another patient's information | Input: patient.sv0001 lists patients, requests other patient, acknowledges alert, reads audit log | Expected: sees only SV-0001; 403; 403; 403"""
    ps = patients_of(client, tokens["patient.sv0001"])
    assert [p["mrn"] for p in ps] == ["SV-0001"]
    assert client.get(f"/api/v1/patients/{ps[0]['id']}/readings", headers=tokens["patient.sv0001"]).status_code == 200
    assert client.get(f"/api/v1/patients/{okafor_patient['id']}", headers=tokens["patient.sv0001"]).status_code == 403
    assert client.put(f"/api/v1/patients/{ps[0]['id']}/thresholds", headers=tokens["patient.sv0001"], json={"thresholds": [{"vital": "HR", "warning_high": 200}]}).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=tokens["patient.sv0001"]).status_code == 403


def test_admin_only_operations(client, tokens, okafor_patient):
    """TC-S11 | Role-based access control for administration | Input: clinician creates patient, creates clinician, reassigns, reads audit log | Expected: 403 for all; admin 2xx"""
    h = tokens["dr.patel"]
    assert client.post("/api/v1/patients", headers=h, json={"synthetic_name": "A B", "age": 50, "condition_codes": ["HTN"]}).status_code == 403
    assert client.post("/api/v1/clinicians", headers=h, json={"username": "x.y", "password": "Abcdefgh12", "full_name": "X Y"}).status_code == 403
    assert client.put(f"/api/v1/patients/{okafor_patient['id']}/assignment", headers=h, json={"clinician_id": None}).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=h).status_code == 403
    r = client.post("/api/v1/clinicians", headers=tokens["admin"], json={"username": "dr.new", "password": "Newpass#2026", "full_name": "Dr New"})
    assert r.status_code == 201
    login(client, "dr.new", "Newpass#2026")


def test_weak_password_rejected(client, tokens):
    """TC-S12 | Password policy | Input: create clinician with 'password1' | Expected: 422"""
    r = client.post("/api/v1/clinicians", headers=tokens["admin"], json={"username": "weak.one", "password": "password12", "full_name": "Weak One"})
    assert r.status_code == 422


def test_deactivated_clinician_loses_access(client, tokens):
    """TC-S13 | Deactivated accounts cannot use existing tokens or log in | Input: admin deactivates dr.chen | Expected: existing token 401; login 401"""
    chen = next(c for c in client.get("/api/v1/clinicians", headers=tokens["admin"]).json() if c["username"] == "dr.chen")
    assert client.patch(f"/api/v1/clinicians/{chen['id']}", headers=tokens["admin"], json={"is_active": False}).status_code == 200
    assert client.get("/api/v1/patients", headers=tokens["dr.chen"]).status_code == 401
    assert client.post("/api/v1/auth/login", json={"username": "dr.chen", "password": "Clinician#2026"}).status_code == 401


def test_security_headers(client):
    """TC-S14 | Defensive HTTP headers on API responses | Input: GET /health | Expected: nosniff, DENY framing, no-store caching"""
    r = client.get("/api/v1/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["X-Frame-Options"] == "DENY" and r.headers["Cache-Control"] == "no-store"
