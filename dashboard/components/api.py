"""Thin client for the Smart Vitals API. The dashboard holds no business logic or data access of
its own: every request carries the signed-in user's JWT and the API enforces access control."""
from __future__ import annotations

import os

import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
SIMULATOR_URL = os.getenv("SIMULATOR_CONTROL_URL", "http://localhost:8100").rstrip("/")
TIMEOUT = 10


class ApiError(Exception):
    def __init__(self, status: int, detail):
        self.status, self.detail = status, detail
        super().__init__(f"{status}: {detail}")


def _detail(resp: requests.Response):
    try:
        return resp.json().get("detail", resp.text)
    except ValueError:
        return resp.text


def login(username: str, password: str) -> dict:
    r = requests.post(f"{API_URL}/api/v1/auth/login", json={"username": username, "password": password}, timeout=TIMEOUT)
    if r.status_code != 200:
        raise ApiError(r.status_code, _detail(r))
    return r.json()


def _request(method: str, path: str, **kw):
    token = st.session_state.get("token")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        r = requests.request(method, f"{API_URL}/api/v1{path}", headers=headers, timeout=TIMEOUT, **kw)
    except requests.RequestException as exc:
        raise ApiError(0, f"API unreachable ({exc.__class__.__name__}). Is the backend running?") from None
    if r.status_code == 401:
        st.session_state.clear()
        raise ApiError(401, "Session expired. Please sign in again.")
    if r.status_code >= 400:
        raise ApiError(r.status_code, _detail(r))
    return None if r.status_code == 204 else r.json()


def get(path: str, **params):
    return _request("GET", path, params={k: v for k, v in params.items() if v is not None})


def post(path: str, body: dict | None = None):
    return _request("POST", path, json=body or {})


def put(path: str, body: dict):
    return _request("PUT", path, json=body)


def patch(path: str, body: dict):
    return _request("PATCH", path, json=body)


def health() -> dict | None:
    try:
        return requests.get(f"{API_URL}/api/v1/health", timeout=3).json()
    except (requests.RequestException, ValueError):
        return None


def simulator(method: str, path: str, body: dict | None = None):
    try:
        r = requests.request(method, f"{SIMULATOR_URL}{path}", json=body, timeout=5)
        return r.status_code, r.json()
    except (requests.RequestException, ValueError) as exc:
        return 0, {"detail": f"Simulator control API unreachable at {SIMULATOR_URL} ({exc.__class__.__name__})"}
