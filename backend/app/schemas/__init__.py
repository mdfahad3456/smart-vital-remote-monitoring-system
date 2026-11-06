"""Pydantic request/response models. Validation at the API boundary rejects malformed input."""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- auth
class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    role: str
    username: str


class UserOut(ORM):
    id: uuid.UUID
    username: str
    email: str | None
    role: str
    is_active: bool
    patient_id: uuid.UUID | None = None
    clinician_id: uuid.UUID | None = None
    full_name: str | None = None
    last_login_at: datetime | None = None


# ---------------------------------------------------------------- clinicians
class ClinicianCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9._-]+$")
    email: str | None = Field(default=None, max_length=255)
    password: str = Field(min_length=10, max_length=256)
    full_name: str = Field(min_length=2, max_length=120)
    specialty: str | None = Field(default=None, max_length=120)
    contact_extension: str | None = Field(default=None, max_length=20)


class ClinicianUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    specialty: str | None = Field(default=None, max_length=120)
    contact_extension: str | None = Field(default=None, max_length=20)
    is_active: bool | None = None


class ClinicianOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    username: str
    full_name: str
    specialty: str | None
    contact_extension: str | None
    is_active: bool
    patient_count: int = 0


# ---------------------------------------------------------------- patients
class Baseline(BaseModel):
    heart_rate: float | None = Field(default=None, ge=20, le=250)
    spo2: float | None = Field(default=None, ge=50, le=100)
    systolic_bp: float | None = Field(default=None, ge=50, le=260)
    diastolic_bp: float | None = Field(default=None, ge=25, le=160)
    temperature_c: float | None = Field(default=None, ge=30, le=43)
    glucose_mg_dl: float | None = Field(default=None, ge=20, le=600)


class PatientCreate(BaseModel):
    synthetic_name: str = Field(min_length=2, max_length=120)
    age: int = Field(ge=18, le=120)
    sex: str | None = Field(default=None, pattern=r"^[FMX]$")
    condition_codes: list[str] = Field(min_length=1)
    prior_admissions_12m: int = Field(default=0, ge=0, le=50)
    assigned_clinician_id: uuid.UUID | None = None
    history_notes: str | None = Field(default=None, max_length=2000)
    baseline: Baseline = Field(default_factory=Baseline)
    interval_seconds: int = Field(default=5, ge=1, le=3600)


class PatientUpdate(BaseModel):
    synthetic_name: str | None = Field(default=None, min_length=2, max_length=120)
    age: int | None = Field(default=None, ge=18, le=120)
    condition_codes: list[str] | None = None
    prior_admissions_12m: int | None = Field(default=None, ge=0, le=50)
    history_notes: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None
    baseline: Baseline | None = None


class AssignmentUpdate(BaseModel):
    clinician_id: uuid.UUID | None


class ClinicianRef(BaseModel):
    id: uuid.UUID
    full_name: str


class LatestReading(BaseModel):
    reading_id: int
    measured_at: datetime
    received_at: datetime
    heart_rate: float | None
    spo2: float | None
    systolic_bp: float | None
    diastolic_bp: float | None
    temperature_c: float | None
    glucose_mg_dl: float | None
    quality_status: str
    quality_detail: dict | None = None
    classification: str | None = None
    source: str | None = None
    probabilities: dict | None = None
    explanation: list | None = None
    anomaly_flag: bool | None = None
    threshold_breaches: dict | None = None


class OpenAlertRef(BaseModel):
    id: uuid.UUID
    alert_type: str
    severity: str
    status: str


class PatientSummary(BaseModel):
    id: uuid.UUID
    mrn: str
    synthetic_name: str
    age: int
    sex: str | None
    condition_codes: list[str]
    risk_category: str
    risk_score: int
    assigned_clinician: ClinicianRef | None
    device_status: str | None
    device_last_seen_at: datetime | None
    monitoring_status: str
    latest: LatestReading | None
    open_alerts: list[OpenAlertRef]
    is_synthetic: bool


class PatientDetail(PatientSummary):
    prior_admissions_12m: int
    history_notes: str | None
    baseline: Baseline
    risk_calculated_at: datetime | None
    device_serial: str | None
    battery_pct: float | None
    interval_seconds: int
    glucose_enabled: bool


class PatientCreated(PatientDetail):
    device_key: str = Field(description="Shown once, for provisioning the patient's gateway")


# ---------------------------------------------------------------- monitoring config & thresholds
class MonitoringConfigOut(ORM):
    interval_seconds: int
    glucose_enabled: bool
    persistence_count: int
    alert_cooldown_minutes: int
    heartbeat_timeout_seconds: int
    status: str
    updated_at: datetime


class MonitoringConfigUpdate(BaseModel):
    interval_seconds: int | None = Field(default=None, ge=1, le=3600)
    persistence_count: int | None = Field(default=None, ge=1, le=10)
    alert_cooldown_minutes: int | None = Field(default=None, ge=0, le=1440)
    heartbeat_timeout_seconds: int | None = Field(default=None, ge=5, le=86400)
    status: str | None = Field(default=None, pattern=r"^(ACTIVE|PAUSED)$")


class ThresholdItem(BaseModel):
    vital: str = Field(pattern=r"^(HR|SPO2|SBP|DBP|TEMP|GLUCOSE)$")
    warning_low: float | None = None
    warning_high: float | None = None
    critical_low: float | None = None
    critical_high: float | None = None
    reason: str | None = Field(default=None, max_length=255)


class ThresholdOut(ThresholdItem):
    updated_at: datetime | None = None
    set_by: str | None = None
    is_default: bool = False


class ThresholdsUpdate(BaseModel):
    thresholds: list[ThresholdItem] = Field(min_length=1, max_length=6)


# ---------------------------------------------------------------- readings & ingestion
class ReadingIn(BaseModel):
    device_serial: str = Field(min_length=1, max_length=32)
    patient_mrn: str = Field(min_length=1, max_length=20)
    sequence_no: int = Field(ge=0)
    measured_at: datetime
    heart_rate: float | None = None
    spo2: float | None = None
    systolic_bp: float | None = None
    diastolic_bp: float | None = None
    temperature_c: float | None = None
    glucose_mg_dl: float | None = None
    battery_pct: float | None = Field(default=None, ge=0, le=100)
    gateway_flags: list[str] = Field(default_factory=list, max_length=10)


class ReadingBatch(BaseModel):
    readings: list[ReadingIn] = Field(min_length=1)


class ReadingResult(BaseModel):
    sequence_no: int
    status: str  # STORED or DUPLICATE
    reading_id: int | None = None
    quality_status: str | None = None
    classification: str | None = None
    source: str | None = None
    alert_action: str | None = None


class IngestResponse(BaseModel):
    received: int
    stored: int
    duplicates: int
    results: list[ReadingResult]


class HeartbeatIn(BaseModel):
    device_serial: str = Field(min_length=1, max_length=32)
    battery_pct: float | None = Field(default=None, ge=0, le=100)
    buffered_readings: int = Field(default=0, ge=0)


class DeviceConfigOut(BaseModel):
    device_serial: str
    patient_mrn: str
    interval_seconds: int
    glucose_enabled: bool
    monitoring_status: str


class ReadingOut(BaseModel):
    id: int
    measured_at: datetime
    received_at: datetime
    heart_rate: float | None
    spo2: float | None
    systolic_bp: float | None
    diastolic_bp: float | None
    temperature_c: float | None
    glucose_mg_dl: float | None
    quality_status: str
    quality_detail: dict | None
    classification: str | None
    source: str | None
    p_critical: float | None
    anomaly_flag: bool | None


# ---------------------------------------------------------------- alerts
class AlertEventOut(ORM):
    event_type: str
    actor_user_id: uuid.UUID | None
    details: dict | None
    created_at: datetime


class AlertOut(BaseModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    patient_mrn: str
    patient_name: str
    clinician_id: uuid.UUID | None
    clinician_name: str | None
    alert_type: str
    severity: str
    status: str
    reason_code: str | None
    message: str
    vitals_snapshot: dict | None
    measured_at: datetime | None
    is_delayed_data: bool
    first_seen_at: datetime
    last_seen_at: datetime
    occurrence_count: int
    acknowledged_at: datetime | None
    acknowledged_by_name: str | None
    resolved_at: datetime | None
    resolved_by_name: str | None
    resolution_note: str | None
    events: list[AlertEventOut] = []


class AlertAction(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


# ---------------------------------------------------------------- dashboard / admin
class DashboardSummary(BaseModel):
    total_patients: int
    risk_counts: dict[str, int]
    active_critical_alerts: int
    active_warning_alerts: int
    active_technical_alerts: int
    devices_online: int
    devices_offline: int
    readings_last_hour: int
    classification_counts_last_hour: dict[str, int]
    recent_activity: list[dict]


class AuditLogOut(ORM):
    id: int
    username: str | None
    action: str
    resource_type: str | None
    resource_id: str | None
    ip_address: str | None
    outcome: str
    details: dict | None
    created_at: datetime


class ModelInfo(BaseModel):
    loaded: bool
    version: str | None
    algorithm: str | None
    critical_threshold: float | None
    feature_count: int | None
    anomaly_detector_loaded: bool
    metadata: dict | None
    fallback_mode: bool
