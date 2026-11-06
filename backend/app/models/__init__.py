"""SQLAlchemy ORM models (PostgreSQL in deployment; SQLite is supported for fast unit tests)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base, UTCDateTime, utcnow

BigIntPK = BigInteger().with_variant(Integer, "sqlite")

ROLES = ("ADMIN", "CLINICIAN", "PATIENT")
RISK_CATEGORIES = ("LOW", "MEDIUM", "HIGH")
QUALITY_STATUSES = ("VALID", "LATE", "MISSING", "INVALID", "SUSPECT_ARTEFACT")
PRED_CLASSES = ("NORMAL", "WARNING", "CRITICAL")
ALERT_TYPES = ("CLINICAL", "TECHNICAL")
ALERT_SEVERITIES = ("WARNING", "CRITICAL")
ALERT_STATUSES = ("OPEN", "ACKNOWLEDGED", "RESOLVED")
THRESHOLD_VITALS = ("HR", "SPO2", "SBP", "DBP", "TEMP", "GLUCOSE")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow, nullable=False)


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(_in("role", ROLES), name="ck_users_role"),
        CheckConstraint("role <> 'PATIENT' OR patient_id IS NOT NULL", name="ck_users_patient_link"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    email: Mapped[str | None] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    patient_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("patients.id", ondelete="CASCADE", use_alter=True, name="fk_users_patient_id"), unique=True
    )

    clinician: Mapped["Clinician | None"] = relationship(back_populates="user", uselist=False)


class Clinician(TimestampMixin, Base):
    __tablename__ = "clinicians"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    specialty: Mapped[str | None] = mapped_column(String(120))
    contact_extension: Mapped[str | None] = mapped_column(String(20))

    user: Mapped[User] = relationship(back_populates="clinician")
    patients: Mapped[list["Patient"]] = relationship(back_populates="assigned_clinician")


class Condition(Base):
    __tablename__ = "conditions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    risk_weight: Mapped[int] = mapped_column(Integer, nullable=False)


class PatientCondition(Base):
    __tablename__ = "patient_conditions"

    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True)
    condition_id: Mapped[int] = mapped_column(ForeignKey("conditions.id"), primary_key=True)
    diagnosed_on: Mapped[date | None] = mapped_column(Date)

    condition: Mapped[Condition] = relationship()


class Patient(TimestampMixin, Base):
    __tablename__ = "patients"
    __table_args__ = (
        CheckConstraint(_in("risk_category", RISK_CATEGORIES), name="ck_patients_risk"),
        CheckConstraint("age BETWEEN 18 AND 120", name="ck_patients_age"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    mrn: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    synthetic_name: Mapped[str] = mapped_column(String(120), nullable=False)
    age: Mapped[int] = mapped_column(Integer, nullable=False)
    sex: Mapped[str | None] = mapped_column(String(1))
    assigned_clinician_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinicians.id", ondelete="SET NULL"), index=True)
    risk_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    risk_category: Mapped[str] = mapped_column(String(8), nullable=False, default="LOW")
    risk_calculated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    prior_admissions_12m: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    history_notes: Mapped[str | None] = mapped_column(Text)
    baseline_heart_rate: Mapped[float | None] = mapped_column(Float)
    baseline_spo2: Mapped[float | None] = mapped_column(Float)
    baseline_systolic_bp: Mapped[float | None] = mapped_column(Float)
    baseline_diastolic_bp: Mapped[float | None] = mapped_column(Float)
    baseline_temperature_c: Mapped[float | None] = mapped_column(Float)
    baseline_glucose_mg_dl: Mapped[float | None] = mapped_column(Float)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    assigned_clinician: Mapped[Clinician | None] = relationship(back_populates="patients")
    condition_links: Mapped[list[PatientCondition]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    monitoring_config: Mapped["MonitoringConfig"] = relationship(back_populates="patient", uselist=False, cascade="all, delete-orphan")
    thresholds: Mapped[list["PatientThreshold"]] = relationship(back_populates="patient", cascade="all, delete-orphan")
    devices: Mapped[list["Device"]] = relationship(back_populates="patient", cascade="all, delete-orphan")

    @property
    def condition_codes(self) -> list[str]:
        return sorted(link.condition.code for link in self.condition_links)

    def baseline(self) -> dict[str, float]:
        return {
            "heart_rate": self.baseline_heart_rate,
            "spo2": self.baseline_spo2,
            "systolic_bp": self.baseline_systolic_bp,
            "diastolic_bp": self.baseline_diastolic_bp,
            "temperature_c": self.baseline_temperature_c,
            "glucose_mg_dl": self.baseline_glucose_mg_dl,
        }


class MonitoringConfig(Base):
    __tablename__ = "monitoring_configs"
    __table_args__ = (
        CheckConstraint("interval_seconds BETWEEN 1 AND 3600", name="ck_mc_interval"),
        CheckConstraint("persistence_count BETWEEN 1 AND 10", name="ck_mc_persistence"),
        CheckConstraint("alert_cooldown_minutes BETWEEN 0 AND 1440", name="ck_mc_cooldown"),
        CheckConstraint("heartbeat_timeout_seconds BETWEEN 5 AND 86400", name="ck_mc_hb"),
        CheckConstraint("status IN ('ACTIVE', 'PAUSED')", name="ck_mc_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), unique=True, nullable=False)
    interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    glucose_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    persistence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    alert_cooldown_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    heartbeat_timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="ACTIVE")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow, nullable=False)

    patient: Mapped[Patient] = relationship(back_populates="monitoring_config")


class PatientThreshold(Base):
    __tablename__ = "patient_thresholds"
    __table_args__ = (
        UniqueConstraint("patient_id", "vital", name="uq_threshold_patient_vital"),
        CheckConstraint(_in("vital", THRESHOLD_VITALS), name="ck_threshold_vital"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True)
    vital: Mapped[str] = mapped_column(String(8), nullable=False)
    warning_low: Mapped[float | None] = mapped_column(Float)
    warning_high: Mapped[float | None] = mapped_column(Float)
    critical_low: Mapped[float | None] = mapped_column(Float)
    critical_high: Mapped[float | None] = mapped_column(Float)
    set_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reason: Mapped[str | None] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow, nullable=False)

    patient: Mapped[Patient] = relationship(back_populates="thresholds")


class Device(TimestampMixin, Base):
    __tablename__ = "devices"
    __table_args__ = (CheckConstraint("status IN ('ONLINE', 'OFFLINE', 'FAULT', 'NEW')", name="ck_device_status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    serial: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True)
    device_type: Mapped[str] = mapped_column(String(64), nullable=False, default="Multi-parameter wearable + home gateway (simulated)")
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="NEW")
    battery_pct: Mapped[float | None] = mapped_column(Float)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    patient: Mapped[Patient] = relationship(back_populates="devices")


class SensorReading(Base):
    __tablename__ = "sensor_readings"
    __table_args__ = (
        UniqueConstraint("device_id", "sequence_no", name="uq_reading_device_seq"),
        Index("ix_readings_patient_time", "patient_id", "measured_at"),
        CheckConstraint(_in("quality_status", QUALITY_STATUSES), name="ck_reading_quality"),
        CheckConstraint("sequence_no >= 0", name="ck_reading_seq"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), nullable=False)
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    sequence_no: Mapped[int] = mapped_column(BigInteger, nullable=False)
    measured_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    heart_rate: Mapped[float | None] = mapped_column(Float)
    spo2: Mapped[float | None] = mapped_column(Float)
    systolic_bp: Mapped[float | None] = mapped_column(Float)
    diastolic_bp: Mapped[float | None] = mapped_column(Float)
    temperature_c: Mapped[float | None] = mapped_column(Float)
    glucose_mg_dl: Mapped[float | None] = mapped_column(Float)
    battery_pct: Mapped[float | None] = mapped_column(Float)
    quality_status: Mapped[str] = mapped_column(String(20), nullable=False)
    quality_detail: Mapped[dict | None] = mapped_column(JSON)
    gateway_flags: Mapped[list | None] = mapped_column(JSON)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    prediction: Mapped["Prediction | None"] = relationship(back_populates="reading", uselist=False)

    def values(self) -> dict[str, float | None]:
        return {
            "heart_rate": self.heart_rate,
            "spo2": self.spo2,
            "systolic_bp": self.systolic_bp,
            "diastolic_bp": self.diastolic_bp,
            "temperature_c": self.temperature_c,
            "glucose_mg_dl": self.glucose_mg_dl,
        }


class ModelVersion(Base):
    __tablename__ = "model_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    artefact_path: Mapped[str] = mapped_column(String(255), nullable=False)
    feature_list: Mapped[list] = mapped_column(JSON, nullable=False)
    metrics: Mapped[dict | None] = mapped_column(JSON)
    trained_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    loaded_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Prediction(Base):
    __tablename__ = "ml_predictions"
    __table_args__ = (
        CheckConstraint(_in("predicted_class", PRED_CLASSES), name="ck_pred_class"),
        CheckConstraint("source IN ('ML', 'THRESHOLD', 'HARD_LIMIT', 'FALLBACK_RULES')", name="ck_pred_source"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    reading_id: Mapped[int] = mapped_column(ForeignKey("sensor_readings.id", ondelete="CASCADE"), unique=True, nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True)
    model_version_id: Mapped[int | None] = mapped_column(ForeignKey("model_versions.id"))
    predicted_class: Mapped[str] = mapped_column(String(10), nullable=False)
    ml_class: Mapped[str | None] = mapped_column(String(10))
    threshold_class: Mapped[str | None] = mapped_column(String(10))
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    probabilities: Mapped[dict | None] = mapped_column(JSON)
    anomaly_score: Mapped[float | None] = mapped_column(Float)
    anomaly_flag: Mapped[bool | None] = mapped_column(Boolean)
    explanation: Mapped[list | None] = mapped_column(JSON)
    threshold_breaches: Mapped[dict | None] = mapped_column(JSON)
    hard_limit_breaches: Mapped[list | None] = mapped_column(JSON)
    is_fallback: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)

    reading: Mapped[SensorReading] = relationship(back_populates="prediction")


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint(_in("alert_type", ALERT_TYPES), name="ck_alert_type"),
        CheckConstraint(_in("severity", ALERT_SEVERITIES), name="ck_alert_severity"),
        CheckConstraint(_in("status", ALERT_STATUSES), name="ck_alert_status"),
        # De-duplication enforced by the database: at most one unresolved alert per patient and type.
        Index(
            "uq_alert_one_open_per_type",
            "patient_id",
            "alert_type",
            unique=True,
            postgresql_where=text("status <> 'RESOLVED'"),
            sqlite_where=text("status <> 'RESOLVED'"),
        ),
        Index("ix_alerts_status_severity", "status", "severity"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True)
    clinician_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinicians.id", ondelete="SET NULL"))
    trigger_reading_id: Mapped[int | None] = mapped_column(ForeignKey("sensor_readings.id", ondelete="SET NULL"))
    alert_type: Mapped[str] = mapped_column(String(10), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(14), nullable=False, default="OPEN")
    reason_code: Mapped[str | None] = mapped_column(String(32))
    message: Mapped[str] = mapped_column(Text, nullable=False)
    vitals_snapshot: Mapped[dict | None] = mapped_column(JSON)
    measured_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    is_delayed_data: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    occurrence_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    resolution_note: Mapped[str | None] = mapped_column(Text)

    patient: Mapped[Patient] = relationship()
    clinician: Mapped[Clinician | None] = relationship()
    events: Mapped[list["AlertEvent"]] = relationship(back_populates="alert", cascade="all, delete-orphan", order_by="AlertEvent.created_at")


class AlertEvent(Base):
    __tablename__ = "alert_events"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    alert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    details: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False, index=True)

    alert: Mapped[Alert] = relationship(back_populates="events")


class PatientAlertStateRow(Base):
    """Persistent counters for the alert policy (smartvitals_core.alerting)."""

    __tablename__ = "patient_alert_state"

    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True)
    consecutive_warning_or_above: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    consecutive_critical: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    consecutive_unusable: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_clinical_resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (CheckConstraint("outcome IN ('SUCCESS', 'DENIED', 'ERROR')", name="ck_audit_outcome"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    username: Mapped[str | None] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str | None] = mapped_column(String(32))
    resource_id: Mapped[str | None] = mapped_column(String(64))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    outcome: Mapped[str] = mapped_column(String(8), nullable=False, default="SUCCESS")
    details: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False, index=True)
