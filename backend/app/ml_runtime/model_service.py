"""Loads the trained classifier and anomaly detector and serves predictions with explanations.

If the model file is missing, cannot be loaded, or a prediction raises an error, the service
reports ``available = False`` / raises ``ModelUnavailable`` and the ingestion pipeline falls back to
the adapted-NEWS2 rules, marking the prediction ``is_fallback = True``. A reading is never dropped
because the model failed (requirement FR-ML-10 / FR-ER-08).
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from smartvitals_core.features import FEATURE_NAMES, neutralise_group
from smartvitals_core.vitals import CLASSES, VITAL_LABELS, VITALS

log = logging.getLogger("smartvitals.model")


def _finite(x) -> bool:
    try:
        return x is not None and bool(np.isfinite(float(x)))
    except (TypeError, ValueError):
        return False


class ModelUnavailable(RuntimeError):
    pass


class ModelService:
    def __init__(self) -> None:
        self.bundle: dict | None = None
        self.iso: dict | None = None
        self.metadata: dict | None = None
        self.path: Path | None = None
        self.load_error: str | None = None
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return self.bundle is not None

    @property
    def version(self) -> str | None:
        return self.bundle["version"] if self.bundle else None

    def load(self, model_path: Path, iso_path: Path | None = None, metadata_path: Path | None = None) -> bool:
        self.path = Path(model_path)
        try:
            bundle = joblib.load(model_path)
            if bundle.get("feature_names") != FEATURE_NAMES:
                raise ValueError("model feature list does not match smartvitals_core.features.FEATURE_NAMES")
            self.bundle = bundle
            self.load_error = None
            log.info("Loaded model %s (%s)", bundle["version"], bundle["algorithm"])
        except Exception as exc:  # noqa: BLE001 - any load failure means fallback mode
            self.bundle = None
            self.load_error = f"{type(exc).__name__}: {exc}"
            log.error("Model unavailable, using rule-based fallback: %s", self.load_error)
        try:
            self.iso = joblib.load(iso_path) if iso_path and Path(iso_path).exists() else None
        except Exception as exc:  # noqa: BLE001
            self.iso = None
            log.warning("Isolation Forest not loaded: %s", exc)
        try:
            self.metadata = json.loads(Path(metadata_path).read_text()) if metadata_path and Path(metadata_path).exists() else None
        except Exception:  # noqa: BLE001
            self.metadata = None
        return self.available

    def unload(self) -> None:
        """Used by tests to simulate a model failure."""
        self.bundle = None
        self.load_error = "unloaded"

    def predict(self, features: pd.DataFrame) -> tuple[int, dict[str, float]]:
        if self.bundle is None:
            raise ModelUnavailable(self.load_error or "model not loaded")
        x = features[FEATURE_NAMES].to_numpy(dtype=float)
        if not np.isfinite(x).all():
            raise ModelUnavailable("non-finite feature values")
        with self._lock:
            proba = self.bundle["model"].predict_proba(x)[0]
        t = self.bundle.get("critical_threshold")
        cls = int(proba.argmax()) if t is None else (2 if proba[2] >= t else int(proba[:2].argmax()))
        return cls, {CLASSES[i]: round(float(p), 4) for i, p in enumerate(proba)}

    def explain(self, features: pd.DataFrame, cls: int, baseline: dict, glucose_monitored: bool) -> list[dict]:
        """Occlusion explanation: drop in P(predicted class) when one vital is set to the patient's baseline."""
        if self.bundle is None or cls == 0:
            return []
        vitals = [v for v in VITALS if (glucose_monitored or v != "glucose_mg_dl") and _finite(baseline.get(v))]
        rows = [features] + [neutralise_group(features, v, baseline, glucose_monitored) for v in vitals]
        x = pd.concat(rows, ignore_index=True)[FEATURE_NAMES].to_numpy(dtype=float)
        with self._lock:
            p = self.bundle["model"].predict_proba(x)[:, cls]
        out = []
        for v, pv in zip(vitals, p[1:]):
            contrib = float(p[0] - pv)
            if contrib > 0.02:
                out.append(
                    {
                        "vital": v,
                        "label": VITAL_LABELS[v],
                        "value": float(features[v].iloc[0]),
                        "baseline": round(float(baseline[v]), 1),
                        "trend_per_step": round(float(features[f"{v}_slope10"].iloc[0]), 3),
                        "contribution": round(contrib, 3),
                    }
                )
        return sorted(out, key=lambda r: -r["contribution"])[:4]

    def anomaly(self, features: pd.DataFrame) -> tuple[float | None, bool | None]:
        if self.iso is None:
            return None, None
        try:
            x = features[self.iso["features"]].to_numpy(dtype=float)
            with self._lock:
                score = float(-self.iso["model"].score_samples(x)[0])
            return round(score, 4), bool(score >= self.iso["threshold"])
        except Exception as exc:  # noqa: BLE001
            log.warning("Anomaly scoring failed: %s", exc)
            return None, None


model_service = ModelService()
