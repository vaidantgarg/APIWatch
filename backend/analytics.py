from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from backend.auth import CurrentUser
from backend.db import Database
from backend.models import CheckResult, Incident, Monitor, Notification, as_utc, utc_now
from backend.monitors import ApiModel, owned_monitor

router = APIRouter(prefix="/api", tags=["analytics"])
MAX_RANGE_DAYS = 366
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]


class DateRange:
    def __init__(self, start: AwareDatetime | None = None, end: AwareDatetime | None = None):
        try:
            self.end = as_utc(end) if end else utc_now()
            self.start = as_utc(start) if start else self.end - timedelta(days=7)
        except OverflowError as error:
            raise HTTPException(422, "Choose dates within the supported UTC range.") from error
        if not timedelta(0) < self.end - self.start <= timedelta(days=MAX_RANGE_DAYS):
            raise HTTPException(422, "Choose an increasing date range of up to 366 days.")


Window = Annotated[DateRange, Depends()]


AUTH_ERRORS = {
    "authentication_failed", "auth_migration_required", "auth_unavailable", "auth_expired", "auth_denied",
    "auth_timeout", "auth_invalid_response", "auth_connection", "auth_rejected",
}


class Metrics(ApiModel):
    authentication_failures: int
    completed: int
    successful: int
    uptime: float | None
    failure_percentage: float | None
    average_latency_ms: float | None
    min_latency_ms: int | None
    max_latency_ms: int | None


class Point(ApiModel):
    id: int
    checked_at: datetime
    status_code: int | None
    latency_ms: int
    success: bool
    error_type: str | None


class History(ApiModel):
    items: list[Point]
    total: int


class IncidentView(ApiModel):
    id: int
    monitor_id: int
    monitor_name: str
    kind: str
    opened_at: datetime
    closed_at: datetime | None
    resolution: str | None
    duration_seconds: int
    tls_hostname: str | None
    tls_expires_at: datetime | None


class AlertView(ApiModel):
    id: int
    incident_id: int
    monitor_name: str
    kind: str
    event_type: str
    channel: str
    delivery_status: str
    attempts: int
    created_at: datetime


class Dashboard(ApiModel):
    total: int
    states: dict[str, int]
    active_incidents: int


def in_window(monitor_id: int, start: datetime, end: datetime) -> tuple:
    return (
        CheckResult.monitor_id == monitor_id,
        CheckResult.checked_at >= start,
        CheckResult.checked_at <= end,
    )


def calculate_metrics(db: Session, monitor_id: int, start: datetime, end: datetime) -> Metrics:
    successful_latency = case((CheckResult.success.is_(True), CheckResult.latency_ms))
    summary_query = select(
        func.count(case((CheckResult.error_type.in_(AUTH_ERRORS), 1))).label("authentication_failures"),
        func.count(CheckResult.id).label("completed_checks"),
        func.count(successful_latency).label("successful_checks"),
        func.avg(successful_latency).label("average_latency_ms"),
        func.min(successful_latency).label("min_latency_ms"),
        func.max(successful_latency).label("max_latency_ms"),
    ).where(*in_window(monitor_id, start, end))
    summary = db.execute(summary_query).one()
    completed = summary.completed_checks
    successful = summary.successful_checks
    average_latency = summary.average_latency_ms
    return Metrics(
        authentication_failures=summary.authentication_failures,
        completed=completed,
        successful=successful,
        uptime=round(successful / completed * 100, 2) if completed else None,
        failure_percentage=round((completed - successful) / completed * 100, 2) if completed else None,
        average_latency_ms=round(float(average_latency), 2) if average_latency is not None else None,
        min_latency_ms=summary.min_latency_ms,
        max_latency_ms=summary.max_latency_ms,
    )


@router.get("/monitors/{monitor_id}/metrics", response_model=Metrics)
def monitor_metrics(monitor_id: int, window: Window, user: CurrentUser, db: Database) -> Metrics:
    owned_monitor(db, user.id, monitor_id, include_archived=True)
    return calculate_metrics(db, monitor_id, window.start, window.end)


@router.get("/monitors/{monitor_id}/checks", response_model=History)
def check_history(
    monitor_id: int, window: Window, user: CurrentUser, db: Database, limit: Limit = 50, offset: Offset = 0,
) -> History:
    owned_monitor(db, user.id, monitor_id, include_archived=True)
    filters = in_window(monitor_id, window.start, window.end)
    total = db.scalar(select(func.count(CheckResult.id)).where(*filters)) or 0
    checks = db.scalars(select(CheckResult).where(*filters).order_by(
        CheckResult.checked_at.desc(), CheckResult.id.desc(),
    ).limit(limit).offset(offset))
    return History(items=[Point.model_validate(check) for check in checks], total=total)


def incident_view(incident: Incident, monitor_name: str) -> IncidentView:
    opened_at = as_utc(incident.opened_at)
    closed_at = as_utc(incident.closed_at) if incident.closed_at else None
    return IncidentView(
        id=incident.id, monitor_id=incident.monitor_id, monitor_name=monitor_name,
        kind=incident.kind, opened_at=opened_at, closed_at=closed_at,
        resolution=incident.resolution,
        duration_seconds=int(((closed_at or utc_now()) - opened_at).total_seconds()),
        tls_hostname=incident.tls_hostname,
        tls_expires_at=as_utc(incident.tls_expires_at) if incident.tls_expires_at else None,
    )


def user_incidents(user_id: int):
    return select(Incident, Monitor.name).join(Monitor).where(Monitor.user_id == user_id)


@router.get("/incidents", response_model=list[IncidentView])
def list_incidents(
    window: Window, user: CurrentUser, db: Database, limit: Limit = 50, offset: Offset = 0,
) -> list[IncidentView]:
    query = user_incidents(user.id).where(
        Incident.opened_at <= window.end,
        (Incident.closed_at.is_(None) | (Incident.closed_at >= window.start)),
    ).order_by(Incident.opened_at.desc(), Incident.id.desc()).limit(limit).offset(offset)
    return [incident_view(incident, name) for incident, name in db.execute(query)]


@router.get("/incidents/{incident_id}", response_model=IncidentView)
def incident_details(incident_id: int, user: CurrentUser, db: Database) -> IncidentView:
    row = db.execute(user_incidents(user.id).where(Incident.id == incident_id)).first()
    if row is None:
        raise HTTPException(404, "Incident not found.")
    return incident_view(*row)


@router.get("/notifications", response_model=list[AlertView])
def list_notifications(
    user: CurrentUser, db: Database, limit: Limit = 50, offset: Offset = 0,
) -> list[AlertView]:
    query = (
        select(Notification, Monitor.name, Incident.kind)
        .join(Incident, Notification.incident_id == Incident.id)
        .join(Monitor, Incident.monitor_id == Monitor.id)
        .where(Notification.user_id == user.id, Monitor.user_id == user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).offset(offset)
    )
    return [
        AlertView(
            id=notice.id, incident_id=notice.incident_id, monitor_name=name, kind=kind,
            event_type=notice.event_type, channel=notice.channel, delivery_status=notice.delivery_status,
            attempts=notice.attempts, created_at=as_utc(notice.created_at),
        )
        for notice, name, kind in db.execute(query)
    ]


@router.get("/dashboard", response_model=Dashboard)
def dashboard(user: CurrentUser, db: Database) -> Dashboard:
    included = (Monitor.user_id == user.id, Monitor.archived_at.is_(None))
    states = dict.fromkeys(("UP", "DOWN", "DEGRADED", "UNKNOWN", "PAUSED"), 0)
    states.update(dict(db.execute(select(Monitor.state, func.count()).where(*included).group_by(Monitor.state)).all()))
    active = db.scalar(select(func.count(Incident.id)).join(Monitor).where(*included, Incident.closed_at.is_(None)))
    return Dashboard(total=sum(states.values()), states=states, active_incidents=active or 0)
