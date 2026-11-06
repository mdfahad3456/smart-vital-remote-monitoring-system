"""Application settings, read from environment variables (see .env.example)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Smart Vitals API"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://smartvitals:smartvitals@localhost:5432/smartvitals"

    # Security. Defaults are for local development ONLY; docker-compose and .env override them.
    jwt_secret: str = "dev-only-change-me-please-32-bytes-minimum!!"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60
    device_key_secret: str = "dev-only-device-secret-change-me"
    login_max_attempts: int = 5
    lockout_minutes: int = 15

    # ML artefacts.
    model_path: Path = REPO_ROOT / "ml" / "models" / "smartvitals_classifier.joblib"
    isolation_forest_path: Path = REPO_ROOT / "ml" / "models" / "isolation_forest.joblib"
    model_metadata_path: Path = REPO_ROOT / "ml" / "models" / "model_metadata.json"

    # Ingestion and reliability.
    late_tolerance_seconds: float = 120.0
    future_tolerance_seconds: float = 60.0
    max_batch_size: int = 500
    consecutive_faults_for_technical_alert: int = 5
    monitor_interval_seconds: float = 10.0
    monitor_enabled: bool = True

    # Seeding (synthetic demo data).
    seed_on_startup: bool = True
    seed_patients: int = 12
    demo_admin_password: str = "Admin#2026"
    demo_clinician_password: str = "Clinician#2026"
    demo_patient_password: str = "Patient#2026"


@lru_cache
def get_settings() -> Settings:
    return Settings()
