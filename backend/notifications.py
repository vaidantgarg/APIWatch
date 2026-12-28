import smtplib
import ssl
from collections.abc import Callable
from datetime import datetime, timedelta
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.models import Incident, Monitor, Notification, User, as_utc, utc_now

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


def build_incident_email(
    notification: Notification,
    *,
    sender_address: str,
    recipient_address: str,
    monitor_name: str,
    incident_kind: str,
    tls_expires_at: datetime | None = None,
) -> EmailMessage:
    event = notification.event_type.lower()
    message = EmailMessage()
    message["From"] = sender_address
    message["To"] = recipient_address
    message["Message-ID"] = f"<apiwatch-notification-{notification.id}@apiwatch.local>"
    if tls_expires_at is not None:
        expiration = as_utc(tls_expires_at).strftime("%Y-%m-%d %H:%M UTC")
        message["Subject"] = "APIWatch TLS certificate expiry warning"
        message.set_content(f"APIWatch observed a certificate for {monitor_name} expiring on {expiration}.")
    else:
        message["Subject"] = f"APIWatch {incident_kind.lower()} incident {event}"
        message.set_content(f"An incident for {monitor_name} was {event}.")
    return message


def deliver_next(
    db: Session,
    sender: Callable[[EmailMessage], None],
    address: str,
    now: datetime | None = None,
) -> bool:
    now = now or utc_now()
    query = (
        select(Notification, User.email, Monitor.name, Incident.kind, Incident.tls_expires_at)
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
    pending_delivery = db.execute(query).first()
    if pending_delivery is None:
        return False
    notification, recipient_address, monitor_name, incident_kind, tls_expires_at = pending_delivery
    notification.attempts += 1
    try:
        message = build_incident_email(
            notification,
            sender_address=address,
            recipient_address=recipient_address,
            monitor_name=monitor_name,
            incident_kind=incident_kind,
            tls_expires_at=tls_expires_at,
        )
        sender(message)
    except (OSError, ValueError):
        if notification.attempts > MAX_EMAIL_RETRIES:
            notification.delivery_status = "FAILED"
        else:
            notification.next_attempt_at = now + timedelta(minutes=RETRY_DELAY_MINUTES)
    else:
        notification.delivery_status = "DELIVERED"
    return True
