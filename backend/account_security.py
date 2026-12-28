import logging
from collections.abc import Callable
from datetime import timedelta
from email.message import EmailMessage
from hashlib import sha256
from secrets import token_urlsafe

from pwdlib import PasswordHash
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.models import User, utc_now
from backend.notifications import smtp_sender

RESET_LIFETIME = timedelta(minutes=30)
RESET_COOLDOWN = timedelta(minutes=1)
password_hash = PasswordHash.recommended()
logger = logging.getLogger(__name__)


def digest_token(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def get_account_mailer(settings: Settings) -> Callable[[EmailMessage], None] | None:
    if not settings.smtp_host or not settings.smtp_from:
        return None
    try:
        return smtp_sender(settings)
    except RuntimeError:
        return None


def warn_if_recovery_disabled(settings: Settings) -> None:
    missing = []
    if not settings.public_app_origin:
        missing.append("APIWATCH_PUBLIC_APP_ORIGIN")
    if not settings.smtp_host:
        missing.append("APIWATCH_SMTP_HOST")
    if not settings.smtp_from:
        missing.append("APIWATCH_SMTP_FROM")
    if settings.smtp_username and not settings.smtp_password:
        missing.append("APIWATCH_SMTP_PASSWORD")
    if missing:
        logger.warning("Password recovery disabled. Missing settings: %s", ", ".join(missing))


def send_account_email(
    sender: Callable[[EmailMessage], None], from_address: str, recipient: str, subject: str, body: str,
) -> None:
    try:
        message = EmailMessage()
        message["From"] = from_address
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body)
        sender(message)
    except (OSError, ValueError):
        logger.warning("Account email delivery failed.")


def build_reset_email(origin: str, token: str) -> str:
    origin = origin.rstrip("/")
    minutes = int(RESET_LIFETIME.total_seconds() // 60)
    return (
        f"Use this link within {minutes} minutes to reset your password:\n\n"
        f"{origin}/reset-password#token={token}\n\n"
        "If you did not request a reset, you can ignore this email."
    )


def issue_reset_token(db: Session, email: str) -> str | None:
    token = token_urlsafe(32)
    expires_at = utc_now() + RESET_LIFETIME
    issued = db.scalar(
        update(User)
        .where(
            User.email == email,
            or_(User.reset_expires_at.is_(None), User.reset_expires_at <= expires_at - RESET_COOLDOWN),
        )
        .values(reset_token_digest=digest_token(token), reset_expires_at=expires_at)
        .returning(User.id)
    )
    db.commit()
    return token if issued is not None else None


def replace_password(db: Session, user_id: int, version: int, password: str, *, reset_digest: str | None = None) -> bool:
    new_hash = password_hash.hash(password)
    query = update(User).where(User.id == user_id, User.session_version == version)
    if reset_digest is not None:
        query = query.where(User.reset_token_digest == reset_digest, User.reset_expires_at > utc_now())
    changed = db.scalar(
        query.values(
            password_hash=new_hash,
            session_version=User.session_version + 1,
            verification_digest=None, verification_expires_at=None,
            reset_token_digest=None,
            reset_expires_at=None,
        ).returning(User.id)
    )
    db.commit()
    return changed is not None


def redeem_reset_token(db: Session, token: str, password: str) -> str | None:
    digest = digest_token(token)
    account = db.execute(
        select(User.id, User.session_version, User.email)
        .where(User.reset_token_digest == digest, User.reset_expires_at > utc_now())
    ).one_or_none()
    if account and replace_password(db, account.id, account.session_version, password, reset_digest=digest):
        return account.email
    return None


def issue_verification(db: Session, email: str) -> str | None:
    token = token_urlsafe(32)
    now = utc_now()
    issued = db.scalar(
        update(User).where(
            User.email == email, User.email_verified_at.is_(None),
            or_(User.verification_expires_at.is_(None),
                User.verification_expires_at <= now + RESET_LIFETIME - RESET_COOLDOWN),
        ).values(
            verification_digest=digest_token(token), verification_expires_at=now + RESET_LIFETIME,
        ).returning(User.id)
    )
    db.commit()
    return token if issued is not None else None


def claim_account(db: Session, token: str, password: str) -> str | None:
    digest = digest_token(token)
    account = db.scalar(select(User).where(
        User.verification_digest == digest, User.email_verified_at.is_(None),
        User.verification_expires_at > utc_now(),
    ))
    if account is None:
        return None
    if password_hash.verify(password, account.password_hash):
        raise ValueError("Choose a fresh password for verification.")
    new_hash = password_hash.hash(password)
    now = utc_now()
    email = db.scalar(
        update(User).execution_options(synchronize_session=False).where(
            User.id == account.id, User.session_version == account.session_version,
            User.verification_digest == digest, User.verification_expires_at > now,
            User.email_verified_at.is_(None),
        ).values(
            password_hash=new_hash, session_version=User.session_version + 1, email_verified_at=now,
            verification_digest=None, verification_expires_at=None, reset_token_digest=None, reset_expires_at=None,
        ).returning(User.email)
    )
    db.commit()
    return email
