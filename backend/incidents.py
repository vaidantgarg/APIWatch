from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import CheckResult, Incident, Monitor, Notification

FAILURES_TO_OPEN = 2
SLOW_CHECKS_TO_OPEN = 3
DOWNTIME_FAILURES = {"unexpected_status", "dns", "connection", "timeout", "tls_expired", "tls_invalid"}


def enqueue_alert(db: Session, monitor: Monitor, incident: Incident, event_type: str, now: datetime) -> None:
    db.flush()
    for channel, status in (("IN_APP", "DELIVERED"), ("EMAIL", "PENDING")):
        db.add(Notification(
            user_id=monitor.user_id,
            incident_id=incident.id,
            event_type=event_type,
            channel=channel,
            delivery_status=status,
            created_at=now,
            next_attempt_at=now,
        ))


def open_incident(db: Session, monitor: Monitor, kind: str, now: datetime) -> Incident:
    incident = Incident(monitor_id=monitor.id, kind=kind, opened_at=now)
    db.add(incident)
    enqueue_alert(db, monitor, incident, "OPENED", now)
    return incident


def close_incident(
    db: Session, monitor: Monitor, incident: Incident, reason: str, now: datetime,
) -> None:
    incident.closed_at = now
    incident.resolution = reason
    if reason == "RECOVERED":
        enqueue_alert(db, monitor, incident, "RECOVERED", now)


def apply_incident_rules(db: Session, monitor: Monitor, result: CheckResult) -> None:
    if not result.success and result.error_type not in DOWNTIME_FAILURES:
        monitor.failure_streak = 0
        monitor.slow_streak = 0
        return
    current = {
        incident.kind: incident
        for incident in db.scalars(select(Incident).where(
            Incident.monitor_id == monitor.id, Incident.closed_at.is_(None), Incident.kind.in_(("DOWN", "DEGRADED")),
        ))
    }
    downtime, latency = current.get("DOWN"), current.get("DEGRADED")
    now = result.checked_at
    slow = result.success and result.latency_ms > monitor.latency_threshold_ms
    monitor.failure_streak = 0 if result.success else monitor.failure_streak + 1
    monitor.slow_streak = monitor.slow_streak + 1 if slow else 0

    if result.success:
        if downtime:
            close_incident(db, monitor, downtime, "RECOVERED", now)
        if latency and not slow:
            close_incident(db, monitor, latency, "RECOVERED", now)
            latency = None
        if not latency and monitor.slow_streak >= SLOW_CHECKS_TO_OPEN:
            latency = open_incident(db, monitor, "DEGRADED", now)
        monitor.state = "DEGRADED" if latency else "UP"
        return

    if downtime or monitor.failure_streak >= FAILURES_TO_OPEN:
        if not downtime:
            open_incident(db, monitor, "DOWN", now)
            if latency:
                close_incident(db, monitor, latency, "SUPERSEDED", now)
        monitor.state = "DOWN"
    elif latency:
        monitor.state = "DEGRADED"
