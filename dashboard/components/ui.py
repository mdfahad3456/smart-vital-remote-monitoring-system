"""Shared styling and small display helpers. Status is always shown as text AND colour (never
colour alone), for accessibility."""
from __future__ import annotations

import html
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import streamlit as st

UK = ZoneInfo("Europe/London")
DISCLAIMER = "Educational prototype using synthetic data only. Not a medical device and not clinically validated."

CLASS_COLOURS = {"NORMAL": "#1b7f3b", "WARNING": "#b35c00", "CRITICAL": "#c0132b", None: "#5f6b7a"}
RISK_COLOURS = {"LOW": "#1b7f3b", "MEDIUM": "#b35c00", "HIGH": "#c0132b"}
QUALITY_TEXT = {
    "VALID": "Valid",
    "LATE": "Delayed data",
    "MISSING": "Sensor: missing values",
    "INVALID": "Sensor: invalid value",
    "SUSPECT_ARTEFACT": "Sensor: suspected artefact",
}
VITALS = [
    ("heart_rate", "Heart rate", "bpm", "HR"),
    ("spo2", "SpO₂", "%", "SPO2"),
    ("systolic_bp", "Systolic BP", "mmHg", "SBP"),
    ("diastolic_bp", "Diastolic BP", "mmHg", "DBP"),
    ("temperature_c", "Temperature", "°C", "TEMP"),
    ("glucose_mg_dl", "Glucose", "mg/dL", "GLUCOSE"),
]

CSS = """
<style>
.block-container {padding-top: 1.4rem; padding-bottom: 2rem;}
.sv-badge {display:inline-block; padding:2px 9px; border-radius:10px; font-size:0.78rem; font-weight:600;
           color:#fff; letter-spacing:0.02em; white-space:nowrap;}
.sv-chip {display:inline-block; padding:1px 8px; border-radius:8px; font-size:0.75rem; border:1px solid #c9d1db;
          color:#334; background:#f4f6f9; margin-right:4px; white-space:nowrap;}
.sv-card {border:1px solid #dde3ea; border-radius:10px; padding:10px 12px; margin-bottom:10px; background:#fff;}
.sv-card.crit {border-left:6px solid #c0132b; background:#fff5f6;}
.sv-card.warn {border-left:6px solid #b35c00; background:#fffaf2;}
.sv-card.tech {border-left:6px solid #5f6b7a; background:#f6f7f9;}
.sv-card.norm {border-left:6px solid #1b7f3b;}
.sv-banner {background:#c0132b; color:#fff; padding:10px 14px; border-radius:8px; font-weight:600; margin-bottom:10px;}
.sv-muted {color:#5f6b7a; font-size:0.8rem;}
.sv-vital {font-size:1.35rem; font-weight:700; line-height:1.1;}
.sv-vlabel {font-size:0.72rem; color:#5f6b7a; text-transform:uppercase; letter-spacing:0.04em;}
.sv-footer {color:#5f6b7a; font-size:0.75rem; border-top:1px solid #e3e7ec; margin-top:24px; padding-top:6px;}
</style>
"""


def esc(value) -> str:
    """HTML-escape any text that came from the API before it goes into unsafe_allow_html markup.
    Names, alert messages and clinician notes are user-supplied, so they must never be rendered as HTML."""
    return html.escape("" if value is None else str(value), quote=True)


def setup_page() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def badge(text: str | None, colour: str) -> str:
    return f'<span class="sv-badge" style="background:{colour}">{esc(text or "-")}</span>'


def class_badge(cls: str | None) -> str:
    return badge(cls or "NOT CLASSIFIED", CLASS_COLOURS.get(cls, "#5f6b7a"))


def risk_badge(risk: str) -> str:
    return badge(f"{risk} RISK", RISK_COLOURS.get(risk, "#5f6b7a"))


def chip(text: str) -> str:
    return f'<span class="sv-chip">{esc(text)}</span>'


def to_dt(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def fmt_time(value, with_date: bool = False) -> str:
    dt = to_dt(value)
    if dt is None:
        return "-"
    local = dt.astimezone(UK)
    return local.strftime("%d %b %H:%M:%S" if with_date else "%H:%M:%S")


def ago(value) -> str:
    dt = to_dt(value)
    if dt is None:
        return "never"
    s = int((datetime.now(timezone.utc) - dt).total_seconds())
    if s < 60:
        return f"{max(s, 0)}s ago"
    if s < 3600:
        return f"{s // 60} min ago"
    return f"{s // 3600} h ago"


def fmt_value(v, unit: str) -> str:
    if v is None:
        return "-"
    return f"{v:g} {unit}".rstrip()


def bp(latest: dict | None) -> str:
    if not latest or latest.get("systolic_bp") is None or latest.get("diastolic_bp") is None:
        return "-"
    return f"{latest['systolic_bp']:g}/{latest['diastolic_bp']:g}"


def footer() -> None:
    st.markdown(f'<div class="sv-footer">Smart Vitals. {DISCLAIMER} All patients are synthetic identities. Times shown in UK local time.</div>', unsafe_allow_html=True)


def show_error(exc) -> None:
    st.error(f"{getattr(exc, 'detail', exc)}")
