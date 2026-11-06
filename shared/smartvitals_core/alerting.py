"""Alert policy: persistence, de-duplication, escalation and cooldown, as a pure state machine.

The backend applies this policy with state loaded from the database; the offline evaluation
(ml/training/evaluate_alerting.py) replays test patients through exactly the same function, so the
alert-level results in the report describe the deployed behaviour.

Rules
-----
* A CRITICAL alert needs ``persistence`` consecutive CRITICAL classifications, unless an absolute
  hard safety limit is breached, which raises it immediately.
* A WARNING alert needs ``persistence`` consecutive classifications of WARNING or worse.
* At most one open clinical alert per patient: new triggers UPDATE it (occurrence count, latest
  vitals) instead of creating duplicates; a CRITICAL trigger on an open WARNING ESCALATEs it.
* After a clinical alert is resolved, new WARNING alerts are suppressed for ``cooldown_s`` seconds.
  CRITICAL alerts are never suppressed.
"""
from __future__ import annotations

from dataclasses import dataclass

NONE = "NONE"
CREATE = "CREATE"
UPDATE = "UPDATE"
ESCALATE = "ESCALATE"
SUPPRESSED = "SUPPRESSED"


@dataclass
class PatientAlertState:
    consecutive_warning_or_above: int = 0
    consecutive_critical: int = 0
    open_severity: str | None = None  # None, "WARNING" or "CRITICAL"
    last_resolved_at: float | None = None  # seconds (any monotonic clock)


@dataclass
class AlertDecision:
    action: str
    severity: str | None = None
    reason: str = ""


def update_counters(state: PatientAlertState, cls: int) -> None:
    state.consecutive_warning_or_above = state.consecutive_warning_or_above + 1 if cls >= 1 else 0
    state.consecutive_critical = state.consecutive_critical + 1 if cls == 2 else 0


def decide(
    state: PatientAlertState,
    cls: int,
    hard_limit: bool,
    now_s: float,
    persistence: int = 2,
    cooldown_s: float = 900.0,
) -> AlertDecision:
    """Update ``state`` with classification ``cls`` (0/1/2) and return what to do.

    The caller must apply the returned action and then set ``state.open_severity`` accordingly
    (``apply`` does this for the in-memory evaluation).
    """
    update_counters(state, cls)
    critical_trigger = cls == 2 and (hard_limit or state.consecutive_critical >= persistence)
    warning_trigger = cls >= 1 and state.consecutive_warning_or_above >= persistence

    if critical_trigger:
        why = "hard safety limit breached" if hard_limit and state.consecutive_critical < persistence else (
            f"{state.consecutive_critical} consecutive critical readings"
        )
        if state.open_severity is None:
            return AlertDecision(CREATE, "CRITICAL", why)
        if state.open_severity == "WARNING":
            return AlertDecision(ESCALATE, "CRITICAL", why)
        return AlertDecision(UPDATE, "CRITICAL", why)

    if warning_trigger:
        if state.open_severity is not None:
            return AlertDecision(UPDATE, state.open_severity, "condition persists")
        if state.last_resolved_at is not None and now_s - state.last_resolved_at < cooldown_s:
            return AlertDecision(SUPPRESSED, "WARNING", "within cooldown after resolution")
        return AlertDecision(CREATE, "WARNING", f"{state.consecutive_warning_or_above} consecutive warning-or-worse readings")
    return AlertDecision(NONE)


def apply(state: PatientAlertState, decision: AlertDecision) -> None:
    if decision.action in (CREATE, ESCALATE):
        state.open_severity = decision.severity


def resolve(state: PatientAlertState, now_s: float) -> None:
    state.open_severity = None
    state.last_resolved_at = now_s
