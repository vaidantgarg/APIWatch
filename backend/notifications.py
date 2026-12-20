import smtplib
import ssl
from collections.abc import Callable
from datetime import datetime, timedelta
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.models import Incident, Monitor, Notification, User, utc_now

MAX_EMAIL_RETRIES = 3
RETRY_DELAY_MINUTES = 2
EMAIL_BATCH_SIZE = 8
EMAIL_TIMEOUT_SECONDS = 5


def smtp_sender(settings: Settings) -> Callable[[EmailMessage], None]:
    if settings.smtp_username and not settings.smtp_password:
        raise RuntimeError("Set APIWATCH_SMTP_PASSWORD for authenticated SMTP.")

    def send(message: EmailMessage) -> None:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=EMAIL_TIMEOUT_SECONDS) as client:
            client.starttls(context=ssl.create_default_context())
            if settings.smtp_username and settings.smtp_password:
                client.login(settings.smtp_username, settings.smtp_password.get_secret_value())
            client.send_message(message)

    return send


def deliver_next(
    db: Session,
    sender: Callable[[EmailMessage], None],
    address: str,
    now: datetime | None = None,
) -> bool:
    now = now or utc_now()
    query = (
        select(Notification, User.email, Monitor.name, Incident.kind)
        .join(User, Notification.user_id == User.id)
        .join(Incident, Notification.incident_id == Incident.id)
        .join(Monitor, Incident.monitor_id == Monitor.id)
        .where(
            Notification.channel == "EMAIL",
            Notification.delivery_status == "PENDING",
            Notification.next_attempt_at <= now,
        )
        .order_by(Notification.next_attempt_at, Notification.id)
        .limit(1)
        .with_for_update(of=Notification, skip_locked=True)
    )
    row = db.execute(query).first()
    if row is None:
        return False
    notice, email, monitor_name, kind = row
    notice.attempts += 1
    try:
        message = EmailMessage()
        message["From"] = address
        message["To"] = email
        message["Subject"] = f"APIWatch {kind.lower()} incident {notice.event_type.lower()}"
        message["Message-ID"] = f"<apiwatch-notification-{notice.id}@apiwatch.local>"
        message.set_content(f"An incident for {monitor_name} was {notice.event_type.lower()}.")
        sender(message)
    except (OSError, ValueError):
        if notice.attempts > MAX_EMAIL_RETRIES:
            notice.delivery_status = "FAILED"
        else:
            notice.next_attempt_at = now + timedelta(minutes=RETRY_DELAY_MINUTES)
    else:
        notice.delivery_status = "DELIVERED"
    return True
