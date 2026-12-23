import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.blocking import BlockingScheduler
from pydantic import ValidationError
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session, sessionmaker

from backend.certificates import record_certificate
from backend.config import Settings, get_settings
from backend.db import session_factory
from backend.incidents import apply_incident_rules
from backend.models import CheckResult, MissedChecks, Monitor, User, as_utc, utc_now
from backend.notifications import EMAIL_BATCH_SIZE, deliver_next, smtp_sender
from backend.request_config import RequestConfig
from backend.targets import Observation, normalize_url, observe

logger = logging.getLogger(__name__)
CHECK_POLL_SECONDS = 5
EMAIL_POLL_SECONDS = 15
Observer = Callable[[str, int, list[str]], Observation]


def observe_saved_monitor(db: Session, monitor: Monitor, settings: Settings) -> Observation:
    try:
        config = RequestConfig.model_validate(monitor.request_config)
    except ValidationError:
        return Observation(None, 0, "request_configuration")
    owner_email = ""
    if config.authorization.kind != "none":
        owner_email = db.scalar(select(User.email).where(User.id == monitor.user_id)) or ""
    return observe(
        monitor.url, monitor.timeout_ms, settings.approved_urls,
        method=monitor.method, request_config=config, expected_status=monitor.expected_status,
        settings=settings, owner_email=owner_email,
    )


def check_monitor(
    db: Session,
    monitor_id: int,
    now: datetime,
    settings: Settings,
    observer: Observer | None = None,
) -> bool:
    monitor = db.scalar(
        select(Monitor).where(
            Monitor.id == monitor_id,
            Monitor.paused.is_(False),
            Monitor.archived_at.is_(None),
            Monitor.next_check_at <= now,
        ).with_for_update(skip_locked=True)
    )
    if monitor is None:
        return False

    first_due = as_utc(monitor.next_check_at)
    interval = timedelta(minutes=monitor.interval_minutes)
    missed = (now - first_due) // interval
    scheduled_at = first_due + missed * interval
    monitor.next_check_at = scheduled_at + interval
    if missed:
        db.add(MissedChecks(monitor_id=monitor.id, first_scheduled_at=first_due, count=missed))

    observation = (
        observer(monitor.url, monitor.timeout_ms, settings.approved_urls)
        if observer is not None else observe_saved_monitor(db, monitor, settings)
    )
    error_type = observation.error_type
    if error_type is None and observation.status_code != monitor.expected_status:
        error_type = "authentication_failed" if observation.status_code in {401, 403} else "unexpected_status"
    result = CheckResult(
        monitor_id=monitor.id,
        scheduled_at=scheduled_at,
        checked_at=max(now, utc_now()),
        status_code=observation.status_code,
        latency_ms=observation.latency_ms,
        success=error_type is None,
        error_type=error_type,
    )
    db.add(result)
    apply_incident_rules(db, monitor, result)
    if observation.tls_expires_at is not None:
        record_certificate(db, monitor, observation.tls_expires_at, result.checked_at)
    return True


def poll_monitors(sessions: sessionmaker[Session], settings: Settings) -> None:
    now = utc_now()
    with sessions() as db:
        ids = list(db.scalars(select(Monitor.id).where(
            Monitor.paused.is_(False),
            Monitor.archived_at.is_(None),
            Monitor.next_check_at <= now,
        ).order_by(Monitor.next_check_at, Monitor.id).limit(settings.worker_concurrency)))

    def run(monitor_id: int) -> None:
        try:
            with sessions.begin() as db:
                check_monitor(db, monitor_id, utc_now(), settings)
        except Exception as error:
            logger.error("Check %s rolled back (%s)", monitor_id, type(error).__name__)

    with ThreadPoolExecutor(max_workers=settings.worker_concurrency) as pool:
        list(pool.map(run, ids))


def poll_email(sessions: sessionmaker[Session], settings: Settings) -> None:
    sender = smtp_sender(settings)
    for _ in range(EMAIL_BATCH_SIZE):
        with sessions.begin() as db:
            if not deliver_next(db, sender, settings.smtp_from):
                return


def prune_history(sessions: sessionmaker[Session], settings: Settings) -> None:
    cutoff = utc_now() - timedelta(days=settings.retention_days)
    with sessions.begin() as db:
        db.execute(delete(CheckResult).where(CheckResult.checked_at < cutoff))
        db.execute(delete(MissedChecks).where(MissedChecks.first_scheduled_at < cutoff))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = get_settings()
    for url in settings.approved_urls:
        normalize_url(url)
    sessions = session_factory(settings.postgres_url())
    with sessions() as db:
        db.execute(text("SELECT 1"))
    if not settings.approved_urls:
        logger.warning("No approved monitoring URLs configured.")
    scheduler = BlockingScheduler(timezone=UTC, job_defaults={"max_instances": 1, "coalesce": True})
    scheduler.add_job(poll_monitors, "interval", seconds=CHECK_POLL_SECONDS, args=(sessions, settings))
    scheduler.add_job(prune_history, "interval", hours=24, next_run_time=utc_now(), args=(sessions, settings))
    if settings.smtp_host and settings.smtp_from:
        smtp_sender(settings)
        scheduler.add_job(poll_email, "interval", seconds=EMAIL_POLL_SECONDS, args=(sessions, settings))
    else:
        logger.info("SMTP is unconfigured. Email notifications remain queued.")
    try:
        scheduler.start()
    except KeyboardInterrupt:
        if scheduler.running:
            scheduler.shutdown()


if __name__ == "__main__":
    main()
