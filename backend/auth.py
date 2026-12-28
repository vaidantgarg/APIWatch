from datetime import datetime, timedelta
from collections.abc import Callable
from email.message import EmailMessage
from functools import lru_cache
from typing import Annotated

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field, SecretStr, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.account_security import (
    RESET_LIFETIME, build_reset_email, claim_account, get_account_mailer, issue_reset_token, issue_verification,
    password_hash, redeem_reset_token, replace_password, send_account_email,
)
from backend.db import AppSettings, Database
from backend.models import User, utc_now

router = APIRouter(prefix="/api/auth", tags=["authentication"])
bearer = HTTPBearer(auto_error=False)
TOKEN_LIFETIME = timedelta(hours=1)
AccountName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
NewPassword = Annotated[SecretStr, Field(min_length=12, max_length=128)]


class Login(BaseModel):
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=128)


class Registration(Login):
    name: AccountName
    password: NewPassword


class ProfileUpdate(BaseModel, extra="forbid"):
    name: AccountName


class RecoveryRequest(BaseModel):
    email: EmailStr


class PasswordReset(BaseModel):
    token: SecretStr = Field(min_length=43, max_length=43)
    password: NewPassword


class PasswordChange(BaseModel):
    current_password: SecretStr = Field(min_length=1, max_length=128)
    password: NewPassword


class Account(BaseModel):
    email_verified_at: datetime | None
    id: int
    name: str
    email: EmailStr


class AccessToken(BaseModel):
    access_token: str
    token_type: str = "bearer"


def unauthorized() -> HTTPException:
    return HTTPException(401, "Invalid or expired credentials.", headers={"WWW-Authenticate": "Bearer"})


def signing_key(settings: AppSettings) -> str:
    try:
        return settings.signing_key()
    except RuntimeError as error:
        raise HTTPException(503, "Authentication configuration is unavailable.") from error


@lru_cache(maxsize=1)
def dummy_hash() -> str:
    return password_hash.hash("APIWatch timing placeholder")


@router.post("/register", status_code=201, response_model=Account)
def register(data: Registration, db: Database) -> User:
    user = User(
        name=data.name,
        email=data.email.casefold(),
        password_hash=password_hash.hash(data.password.get_secret_value()),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if db.scalar(select(User.id).where(User.email == user.email)) is not None:
            raise HTTPException(409, "An account already uses this email.") from error
        raise
    return user


@router.post("/login", response_model=AccessToken)
def login(data: Login, db: Database, settings: AppSettings) -> AccessToken:
    key = signing_key(settings)
    user = db.scalar(select(User).where(User.email == data.email.casefold()))
    valid = password_hash.verify(
        data.password.get_secret_value(),
        user.password_hash if user else dummy_hash(),
    )
    if user is None or not valid:
        raise unauthorized()
    now = utc_now()
    token = jwt.encode(
        {"sub": str(user.id), "iat": now, "exp": now + TOKEN_LIFETIME, "iss": "apiwatch", "ver": user.session_version},
        key,
        algorithm="HS256",
    )
    return AccessToken(access_token=token)


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Database,
    settings: AppSettings,
) -> User:
    if credentials is None:
        raise unauthorized()
    key = signing_key(settings)
    try:
        payload = jwt.decode(
            credentials.credentials,
            key,
            algorithms=["HS256"],
            issuer="apiwatch",
            options={"require": ["sub", "iat", "exp", "iss"]},
        )
        user_id = int(payload["sub"])
        if not 0 < user_id <= 2_147_483_647:
            raise unauthorized()
    except (jwt.InvalidTokenError, ValueError) as error:
        raise unauthorized() from error
    user = db.get(User, user_id)
    if user is None or payload.get("ver", 0) != user.session_version:
        raise unauthorized()
    return user


CurrentUser = Annotated[User, Depends(current_user)]


@router.get("/me", response_model=Account)
def get_account(user: CurrentUser) -> User:
    return user


@router.patch("/me", response_model=Account)
def update_profile(data: ProfileUpdate, user: CurrentUser, db: Database) -> User:
    user.name = data.name
    db.commit()
    return user


def account_mailer(settings: AppSettings) -> Callable[[EmailMessage], None] | None:
    return get_account_mailer(settings)


AccountMailer = Annotated[Callable[[EmailMessage], None] | None, Depends(account_mailer)]


RECOVERY_ACCEPTED = {"message": "If recovery is available for this email, you’ll receive a reset link."}


@router.post("/forgot-password", status_code=202)
def forgot_password(
    data: RecoveryRequest, db: Database, settings: AppSettings, mailer: AccountMailer, tasks: BackgroundTasks,
) -> dict[str, str]:
    if not settings.public_app_origin or not mailer:
        return RECOVERY_ACCEPTED

    email = data.email.casefold()
    token = issue_reset_token(db, email)
    if token:
        tasks.add_task(
            send_account_email,
            mailer,
            settings.smtp_from,
            email,
            "Reset your APIWatch password",
            build_reset_email(str(settings.public_app_origin), token),
        )
    return RECOVERY_ACCEPTED


def notify_password_change(tasks: BackgroundTasks, settings: AppSettings, mailer: AccountMailer, email: str) -> None:
    if mailer:
        tasks.add_task(
            send_account_email, mailer, settings.smtp_from, email, "Your APIWatch password changed",
            "Your password was changed and existing sessions were signed out. "
            "If you did not make this change, request a password reset.",
        )


@router.post("/reset-password", status_code=204)
def reset_password(
    data: PasswordReset, db: Database, settings: AppSettings, mailer: AccountMailer, tasks: BackgroundTasks,
) -> None:
    email = redeem_reset_token(db, data.token.get_secret_value(), data.password.get_secret_value())
    if email is None:
        raise HTTPException(400, "This reset link is invalid or has expired.")
    notify_password_change(tasks, settings, mailer, email)


@router.post("/me/password", status_code=204)
def change_password(
    data: PasswordChange, user: CurrentUser, db: Database, settings: AppSettings,
    mailer: AccountMailer, tasks: BackgroundTasks,
) -> None:
    current_password = data.current_password.get_secret_value()
    if not password_hash.verify(current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect.")
    if data.password.get_secret_value() == current_password:
        raise HTTPException(400, "Choose a different password.")
    if not replace_password(db, user.id, user.session_version, data.password.get_secret_value()):
        raise unauthorized()
    notify_password_change(tasks, settings, mailer, user.email)

@router.post("/request-verification", status_code=202)
def request_verification(
    data: RecoveryRequest, db: Database, settings: AppSettings, mailer: AccountMailer, tasks: BackgroundTasks,
) -> dict[str, str]:
    accepted = {"message": "If eligible, check your inbox for a verification link."}
    if not settings.public_app_origin or not mailer:
        return accepted
    email = data.email.casefold()
    token = issue_verification(db, email)
    if token:
        origin = str(settings.public_app_origin).rstrip("/")
        minutes = RESET_LIFETIME // timedelta(minutes=1)
        tasks.add_task(
            send_account_email, mailer, settings.smtp_from, email, "Verify your APIWatch email",
            f"To claim your account, choose a fresh password within {minutes} minutes.\n\n"
            f"{origin}/verify-email#token={token}\n\n"
            "Ignore this message if you did not request verification.",
        )
    return accepted


@router.post("/verify-email", status_code=204)
def verify_email(
    data: PasswordReset, db: Database, settings: AppSettings, mailer: AccountMailer, tasks: BackgroundTasks,
) -> None:
    try:
        email = claim_account(db, data.token.get_secret_value(), data.password.get_secret_value())
    except ValueError as error:
        raise HTTPException(400, "Choose a fresh password for verification.") from error
    if not email:
        raise HTTPException(400, "This verification link is invalid or expired.")
    notify_password_change(tasks, settings, mailer, email)
