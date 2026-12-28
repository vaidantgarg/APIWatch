from datetime import UTC, datetime

from sqlalchemy import (
    JSON, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, LargeBinary, String, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("reset_token_digest", name="uq_users_reset_token_digest"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    session_version: Mapped[int] = mapped_column(default=0, server_default="0")
    email_verified_at: Mapped[datetime | None]
    verification_digest: Mapped[str | None] = mapped_column(String(64), unique=True)
    verification_expires_at: Mapped[datetime | None]
    reset_token_digest: Mapped[str | None] = mapped_column(String(64))
    reset_expires_at: Mapped[datetime | None]


class AuthProfile(Base):
    __tablename__ = "auth_profiles"
    __table_args__ = (
        UniqueConstraint("user_id", "id", name="uq_profile_owner"),
        UniqueConstraint("user_id", "name", name="uq_profile_name"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(20))
    url: Mapped[str] = mapped_column(String(2048))
    methods: Mapped[list[str]] = mapped_column(JSON)
    cached_token: Mapped[bytes | None] = mapped_column(LargeBinary)
    refresh_at: Mapped[datetime | None]
    lease_id: Mapped[str | None] = mapped_column(String(32))
    lease_until: Mapped[datetime | None]
    ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_version: Mapped[int]
    version: Mapped[int] = mapped_column(default=1)
    revoked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)


class Monitor(Base):
    __tablename__ = "monitors"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id", "auth_profile_id"], ["auth_profiles.user_id", "auth_profiles.id"],
            name="fk_monitor_owned_profile",
        ),
        CheckConstraint("interval_minutes IN (1, 5, 15)", name="monitor_interval"),
        CheckConstraint("timeout_ms > 0 AND timeout_ms < interval_minutes * 60000", name="monitor_timeout"),
        Index("ix_monitors_due", "paused", "archived_at", "next_check_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(String(2048))
    method: Mapped[str] = mapped_column(String(5), default="GET", server_default="GET")
    auth_profile_id: Mapped[str | None] = mapped_column(String(64))
    request_config: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=dict, server_default="{}")
    interval_minutes: Mapped[int]
    expected_status: Mapped[int]
    timeout_ms: Mapped[int]
    latency_threshold_ms: Mapped[int]
    state: Mapped[str] = mapped_column(String(12), default="UNKNOWN")
    paused: Mapped[bool] = mapped_column(default=False)
    next_check_at: Mapped[datetime] = mapped_column(default=utc_now)
    archived_at: Mapped[datetime | None]
    failure_streak: Mapped[int] = mapped_column(default=0)
    slow_streak: Mapped[int] = mapped_column(default=0)
    tls_expires_at: Mapped[datetime | None]
    tls_checked_at: Mapped[datetime | None]


class CheckResult(Base):
    __tablename__ = "check_results"
    __table_args__ = (
        UniqueConstraint("monitor_id", "scheduled_at", name="uq_check_schedule"),
        Index("ix_checks_monitor_checked", "monitor_id", "checked_at", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    monitor_id: Mapped[int] = mapped_column(ForeignKey("monitors.id"))
    scheduled_at: Mapped[datetime]
    checked_at: Mapped[datetime]
    status_code: Mapped[int | None]
    latency_ms: Mapped[int]
    success: Mapped[bool]
    error_type: Mapped[str | None] = mapped_column(String(30))


class MissedChecks(Base):
    __tablename__ = "missed_checks"
    __table_args__ = (UniqueConstraint("monitor_id", "first_scheduled_at", name="uq_missed_schedule"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    monitor_id: Mapped[int] = mapped_column(ForeignKey("monitors.id"))
    first_scheduled_at: Mapped[datetime]
    count: Mapped[int]


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        Index("uq_incidents_tls_certificate", "monitor_id", "tls_hostname", "tls_expires_at", unique=True),
        Index(
            "uq_incidents_open",
            "monitor_id",
            "kind",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
            sqlite_where=text("closed_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    monitor_id: Mapped[int] = mapped_column(ForeignKey("monitors.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12))
    opened_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]
    resolution: Mapped[str | None] = mapped_column(String(16))
    tls_hostname: Mapped[str | None] = mapped_column(String(253))
    tls_expires_at: Mapped[datetime | None]


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("incident_id", "event_type", "channel", name="uq_alert_event"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"))
    event_type: Mapped[str] = mapped_column(String(12))
    channel: Mapped[str] = mapped_column(String(12))
    delivery_status: Mapped[str] = mapped_column(String(16))
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(default=utc_now)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
