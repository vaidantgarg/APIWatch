from datetime import timedelta
from functools import lru_cache
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from pydantic import BaseModel, EmailStr, Field, SecretStr, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.db import AppSettings, Database
from backend.models import User, utc_now

router = APIRouter(prefix="/api/auth", tags=["authentication"])
bearer = HTTPBearer(auto_error=False)
password_hash = PasswordHash.recommended()
TOKEN_LIFETIME = timedelta(hours=1)


class Login(BaseModel):
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=128)


class Registration(Login):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    password: SecretStr = Field(min_length=12, max_length=128)


class Account(BaseModel):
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
        {"sub": str(user.id), "iat": now, "exp": now + TOKEN_LIFETIME, "iss": "apiwatch"},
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
    if user is None:
        raise unauthorized()
    return user


CurrentUser = Annotated[User, Depends(current_user)]


@router.get("/me", response_model=Account)
def get_account(user: CurrentUser) -> User:
    return user
