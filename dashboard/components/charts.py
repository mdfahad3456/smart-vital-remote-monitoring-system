"""Plotly trend charts for vital signs.

* Lines connect VALID/LATE readings only and BREAK across gaps (missing data is never interpolated).
* Readings with sensor problems are drawn as grey crosses, so artefacts are visible but distinct.
* Warning/Critical classifications are coloured markers; patient thresholds are dashed lines.
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from .ui import CLASS_COLOURS, UK, VITALS


def readings_frame(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["measured_at"] = pd.to_datetime(df["measured_at"], utc=True, format="ISO8601").dt.tz_convert(UK)
    return df.sort_values("measured_at").reset_index(drop=True)


def _with_gaps(df: pd.DataFrame, col: str) -> tuple[list, list]:
    """Insert None where consecutive valid readings are far apart, so the line breaks."""
    d = df[df["quality_status"].isin(["VALID", "LATE"]) & df[col].notna()][["measured_at", col]]
    if d.empty:
        return [], []
    xs, ys = [], []
    prev, prev_gap = None, None
    for t, y in zip(d["measured_at"], d[col]):
        if prev is not None:
            gap = (t - prev).total_seconds()
            # Break the line when a gap is much longer than the local reading interval.
            if gap > max(2.5 * (prev_gap or gap), 20.0):
                xs.append(None)
                ys.append(None)
            prev_gap = gap
        xs.append(t)
        ys.append(y)
        prev = t
    return xs, ys


def vitals_figure(df: pd.DataFrame, thresholds: dict[str, dict], glucose: bool, alerts: list[dict] | None = None, height_per: int = 150) -> go.Figure:
    vitals = [v for v in VITALS if glucose or v[0] != "glucose_mg_dl"]
    fig = make_subplots(rows=len(vitals), cols=1, shared_xaxes=True, vertical_spacing=0.025, subplot_titles=[f"{label} ({unit})" for _, label, unit, _ in vitals])
    for i, (col, label, unit, code) in enumerate(vitals, start=1):
        xs, ys = _with_gaps(df, col)
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(color="#2f5d8a", width=1.6), name=label, showlegend=False, hovertemplate=f"%{{y}} {unit}<br>%{{x|%H:%M:%S}}<extra></extra>"), row=i, col=1)
        for cls in ("WARNING", "CRITICAL"):
            m = df[(df["classification"] == cls) & df[col].notna()]
            if not m.empty:
                fig.add_trace(
                    go.Scatter(x=m["measured_at"], y=m[col], mode="markers", marker=dict(color=CLASS_COLOURS[cls], size=6, symbol="circle" if cls == "WARNING" else "diamond"), name=cls.title(), legendgroup=cls, showlegend=i == 1, hovertemplate=f"{cls}: %{{y}} {unit}<br>%{{x|%H:%M:%S}}<extra></extra>"),
                    row=i,
                    col=1,
                )
        bad = df[~df["quality_status"].isin(["VALID", "LATE"]) & df[col].notna()]
        if not bad.empty:
            fig.add_trace(
                go.Scatter(x=bad["measured_at"], y=bad[col], mode="markers", marker=dict(color="#8a94a3", size=7, symbol="x"), name="Sensor issue (not classified)", legendgroup="bad", showlegend=i == 1, text=bad["quality_status"], hovertemplate="%{text}: %{y}<br>%{x|%H:%M:%S}<extra></extra>"),
                row=i,
                col=1,
            )
        t = thresholds.get(code) or {}
        for key, colour in (("warning_low", "#b35c00"), ("warning_high", "#b35c00"), ("critical_low", "#c0132b"), ("critical_high", "#c0132b")):
            if t.get(key) is not None:
                fig.add_hline(y=t[key], line=dict(color=colour, width=1, dash="dash"), opacity=0.55, row=i, col=1)
    for a in alerts or []:
        if a.get("measured_at") and a["alert_type"] == "CLINICAL":
            fig.add_vline(x=pd.to_datetime(a["measured_at"], utc=True, format="ISO8601").tz_convert(UK), line=dict(color=CLASS_COLOURS[a["severity"]], width=1, dash="dot"), opacity=0.6)
    fig.update_layout(height=height_per * len(vitals) + 60, margin=dict(l=10, r=10, t=40, b=10), legend=dict(orientation="h", y=1.02, x=0, yanchor="bottom"), plot_bgcolor="#fbfcfd", hovermode="x unified")
    fig.update_annotations(font_size=11)
    fig.update_xaxes(showgrid=True, gridcolor="#eef1f4")
    fig.update_yaxes(showgrid=True, gridcolor="#eef1f4", zeroline=False)
    return fig
