from datetime import datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.incidents import close_incident, enqueue_alert
from backend.models import Incident, Monitor, Notification, as_utc

TLS_EXPIRY = "TLS_EXPIRY"
EXPIRY_EVENTS = {1: "TLS_1D", 7: "TLS_7D", 30: "TLS_30D"}


def expiry_threshold(expires_at: datetime, checked_at: datetime) -> int | None:
    remaining = expires_at - checked_at
    return next((days for days in EXPIRY_EVENTS if remaining <= timedelta(days=days)), None)


def close_certificate_warnings(db: Session, monitor: Monitor, reason: str, now: datetime) -> None:
    open_warnings = db.scalars(select(Incident).where(
        Incident.monitor_id == monitor.id, Incident.kind == TLS_EXPIRY, Incident.closed_at.is_(None),
    ))
    for warning in open_warnings:
        close_incident(db, monitor, warning, reason, now)


def record_certificate(db: Session, monitor: Monitor, expires_at: datetime, checked_at: datetime) -> None:
    target = urlsplit(monitor.url)
    if target.scheme != "https" or target.hostname is None:
        return
    hostname = target.hostname.rstrip(".")
    previous_expiry = as_utc(monitor.tls_expires_at) if monitor.tls_expires_at else None
    previous_check = as_utc(monitor.tls_checked_at) if monitor.tls_checked_at else None
    monitor.tls_expires_at = expires_at
    monitor.tls_checked_at = checked_at
    threshold = expiry_threshold(expires_at, checked_at)
    if previous_expiry != expires_at:
        close_certificate_warnings(db, monitor, "CERT_CHANGED", checked_at)
    elif previous_check is not None and threshold == expiry_threshold(expires_at, previous_check):
        return
    if threshold is None:
        return

    warning = db.scalar(select(Incident).where(
        Incident.monitor_id == monitor.id,
        Incident.tls_hostname == hostname,
        Incident.tls_expires_at == expires_at,
    ))
    if warning is None:
        warning = Incident(
            monitor_id=monitor.id, kind=TLS_EXPIRY, opened_at=checked_at,
            tls_hostname=hostname, tls_expires_at=expires_at,
        )
        db.add(warning)
    elif warning.closed_at is not None:
        warning.closed_at = warning.resolution = None

    more_urgent_events = [event for days, event in EXPIRY_EVENTS.items() if days <= threshold]
    existing_notice = db.scalar(select(Notification.id).where(
        Notification.incident_id == warning.id,
        Notification.channel == "IN_APP",
        Notification.event_type.in_(more_urgent_events),
    ).limit(1)) if warning.id is not None else None
    if existing_notice is None:
        enqueue_alert(db, monitor, warning, EXPIRY_EVENTS[threshold], checked_at)
