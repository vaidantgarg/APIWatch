from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_serializer, model_validator
from pydantic.alias_generators import to_camel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.auth import CurrentUser
from backend.certificates import TLS_EXPIRY
from backend.db import AppSettings, Database
from backend.incidents import close_incident
from backend.models import Incident, Monitor, User, as_utc, utc_now
from backend.profile_service import available_profile, validation_credential
from backend.vault import VaultUnavailable
from backend.request_config import Method, RequestConfig, RequestPolicyError, authorize_request
from backend.targets import TargetRejected, approved_url

router = APIRouter(prefix="/api/monitors", tags=["monitors"])
MonitorName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
MonitorUrl = Annotated[str, Field(max_length=2048)]
Interval = Literal[1, 5, 15]
StatusCode = Annotated[int, Field(ge=100, le=599, strict=True)]
Timeout = Annotated[int, Field(ge=1, le=30_000, strict=True)]
Threshold = Annotated[int, Field(ge=1, le=900_000, strict=True)]


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class MonitorInput(ApiModel):
    model_config = ConfigDict(extra="forbid")

    name: MonitorName
    url: MonitorUrl
    method: Method = "GET"
    request_config: RequestConfig = Field(default_factory=RequestConfig)
    interval_minutes: Interval
    expected_status: StatusCode = 200
    timeout_ms: Timeout = 5000
    latency_threshold_ms: Threshold = 1000

    @model_validator(mode="after")
    def validate_constraints(self) -> "MonitorInput":
        self.request_config.validate_method(self.method)
        if self.timeout_ms >= self.interval_minutes * 60_000:
            raise ValueError("Timeout must be shorter than the interval.")
        return self


class MonitorUpdate(ApiModel):
    model_config = ConfigDict(extra="forbid")

    name: MonitorName | None = None
    url: MonitorUrl | None = None
    method: Method | None = None
    request_config: RequestConfig | None = None
    interval_minutes: Interval | None = None
    expected_status: StatusCode | None = None
    timeout_ms: Timeout | None = None
    latency_threshold_ms: Threshold | None = None
    paused: bool | None = None


class MonitorView(MonitorInput):
    id: int
    state: str
    paused: bool
    next_check_at: datetime
    archived_at: datetime | None
    tls_expires_at: datetime | None
    tls_checked_at: datetime | None

    @field_serializer("tls_expires_at", "tls_checked_at")
    def tls_timestamp(self, value: datetime | None) -> datetime | None:
        return as_utc(value) if value else None


def owned_monitor(
    db: Session, user_id: int, monitor_id: int, *, lock: bool = False, include_archived: bool = False,
) -> Monitor:
    query = select(Monitor).where(
        Monitor.id == monitor_id,
        Monitor.user_id == user_id,
    )
    if not include_archived:
        query = query.where(Monitor.archived_at.is_(None))
    monitor = db.scalar(query.with_for_update() if lock else query)
    if monitor is None:
        raise HTTPException(404, "Monitor not found.")
    return monitor


def validate_monitor_request(data: MonitorInput, settings: AppSettings, owner: User, db: Session) -> str:
    try:
        url = approved_url(data.url, settings.approved_urls)
        reference = data.request_config.authorization
        credential = None
        if reference.kind != "none":
            profile = available_profile(db, owner, reference, str(url), data.method)
            credential = validation_credential(profile, settings)
        authorize_request(url, data.method, data.request_config, settings, credential)
        return str(url)
    except VaultUnavailable:
        raise HTTPException(503, "Profile encryption is unavailable.") from None
    except (TargetRejected, RequestPolicyError) as error:
        raise HTTPException(422, str(error)) from error


@router.get("", response_model=list[MonitorView])
def list_monitors(db: Database, user: CurrentUser) -> list[Monitor]:
    query = select(Monitor).where(Monitor.user_id == user.id, Monitor.archived_at.is_(None))
    return list(db.scalars(query.order_by(Monitor.id.desc())))


@router.post("", response_model=MonitorView, status_code=201)
def add_monitor(data: MonitorInput, db: Database, user: CurrentUser, settings: AppSettings) -> Monitor:
    url = validate_monitor_request(data, settings, user, db)
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    count = db.scalar(
        select(func.count()).select_from(Monitor).where(
            Monitor.user_id == user.id, Monitor.archived_at.is_(None),
        )
    )
    if count is not None and count >= settings.monitor_limit:
        raise HTTPException(409, "Monitor limit reached.")
    monitor = Monitor(
        user_id=user.id, auth_profile_id=data.request_config.authorization.credential_ref,
        **data.model_dump(mode="json", exclude={"url"}), url=url,
    )
    db.add(monitor)
    db.commit()
    return monitor


@router.get("/{monitor_id}", response_model=MonitorView)
def get_monitor(monitor_id: int, db: Database, user: CurrentUser) -> Monitor:
    return owned_monitor(db, user.id, monitor_id, include_archived=True)


def close_monitor_incidents(
    db: Session, monitor: Monitor, reason: str, now: datetime, *, include_tls: bool,
) -> None:
    query = select(Incident).where(Incident.monitor_id == monitor.id, Incident.closed_at.is_(None))
    if not include_tls:
        query = query.where(Incident.kind != TLS_EXPIRY)
    for incident in db.scalars(query):
        close_incident(db, monitor, incident, reason, now)


def change_target(db: Session, monitor: Monitor, new_url: str) -> None:
    old_target, new_target = urlsplit(monitor.url), urlsplit(new_url)
    origin_changed = (old_target.scheme, old_target.hostname) != (new_target.scheme, new_target.hostname)
    if origin_changed:
        monitor.tls_expires_at = monitor.tls_checked_at = None
    close_monitor_incidents(db, monitor, "TARGET_CHANGED", utc_now(), include_tls=origin_changed)


@router.patch("/{monitor_id}", response_model=MonitorView)
def update_monitor(
    monitor_id: int, data: MonitorUpdate, db: Database, user: CurrentUser, settings: AppSettings,
) -> Monitor:
    monitor = owned_monitor(db, user.id, monitor_id, lock=True)
    changes = data.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        raise HTTPException(422, "Monitor settings cannot be null.")
    settings_changes = {key: value for key, value in changes.items() if key != "paused"}
    previous = MonitorInput.model_validate(monitor).model_dump(mode="json")
    try:
        merged = MonitorInput.model_validate(previous | settings_changes)
    except ValidationError as error:
        raise HTTPException(422, "Invalid monitor settings.") from error
    paused = changes.get("paused", monitor.paused)
    if not paused or {"url", "method", "request_config"}.intersection(settings_changes):
        reference = merged.request_config.authorization.credential_ref
        old_reference = previous["request_config"]["authorization"]["credential_ref"]
        if reference and monitor.auth_profile_id is None and reference == old_reference:
            raise HTTPException(422, "Legacy authentication needs verified migration or a replacement profile.")
        merged.url = validate_monitor_request(merged, settings, user, db)
        monitor.auth_profile_id = reference
    merged_values = merged.model_dump(mode="json")
    if monitor.url != merged.url:
        change_target(db, monitor, merged.url)

    reset_streaks = any(previous[key] != merged_values[key] for key in settings_changes if key != "name")
    if reset_streaks or (monitor.paused and not paused):
        monitor.next_check_at = utc_now()
        monitor.failure_streak = monitor.slow_streak = 0
        monitor.state = "UNKNOWN"
    if paused:
        monitor.state = "PAUSED"
    monitor.paused = paused
    for field, value in merged_values.items():
        setattr(monitor, field, value)
    db.commit()
    return monitor


@router.delete("/{monitor_id}", status_code=204)
def archive_monitor(monitor_id: int, db: Database, user: CurrentUser) -> None:
    monitor = owned_monitor(db, user.id, monitor_id, lock=True)
    archived_at = utc_now()
    monitor.archived_at = archived_at
    monitor.paused = True
    monitor.state = "PAUSED"
    close_monitor_incidents(db, monitor, "ARCHIVED", archived_at, include_tls=True)
    db.commit()
