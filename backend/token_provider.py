"""Resolve a profile immediately before sending a check. Token renewals are shared across processes."""
from contextlib import contextmanager
from datetime import datetime, timedelta
from secrets import token_hex
from time import monotonic, sleep

from pydantic import SecretStr
from sqlalchemy.orm import Session

from backend.config import Settings, StaticCredential
from backend.models import AuthProfile, as_utc, utc_now
from backend.profile_service import (
    UNAVAILABLE, owned_profile, token_configuration, validation_credential,
)
from backend.request_config import RequestConfig, RequestPolicyError, authorize_request
from backend.targets import Observation, TargetRejected, approved_url, observe
from backend.token_endpoint import AuthenticationFailure, TOKEN_KINDS, acquire_grant
from backend.vault import VaultUnavailable, seal, unseal


@contextmanager
def cache_transaction(db: Session):
    # Do not commit the worker's monitor lock or its pending check to publish a token.
    if db.get_bind().dialect.name == "sqlite":
        with db.begin_nested():
            yield db
    else:
        with Session(db.get_bind(), expire_on_commit=False) as cache, cache.begin():
            yield cache


def current_revision(db: Session, original: AuthProfile, *, lock: bool) -> AuthProfile:
    row = owned_profile(db, original.user_id, original.id, lock=lock)
    if (
        row is None or row.revoked_at or not row.ciphertext or row.version != original.version
        or row.url != original.url or row.kind != original.kind or row.methods != original.methods
    ):
        raise AuthenticationFailure("auth_unavailable")
    return row


def publish(
    db: Session, source: AuthProfile, lease: str, encrypted: bytes | None, refresh_at: datetime | None,
) -> None:
    with cache_transaction(db) as cache:
        row = current_revision(cache, source, lock=True)
        if row.lease_id != lease:
            raise AuthenticationFailure("auth_unavailable")
        row.cached_token = encrypted
        row.refresh_at = refresh_at
        row.lease_id = None
        # A short cooldown bounds duplicate login attempts when a provider fails.
        row.lease_until = None if encrypted else utc_now() + timedelta(seconds=5)


def reusable_token(
    db: Session, source: AuthProfile, settings: Settings, deadline: float, rejected: bytes | None = None,
) -> tuple[SecretStr, bytes]:
    config = token_configuration(source, settings)
    lease = token_hex(16)
    while monotonic() < deadline:
        with cache_transaction(db) as cache:
            row = current_revision(cache, source, lock=True)
            now = utc_now()
            if row.cached_token and row.cached_token != rejected and row.refresh_at and as_utc(row.refresh_at) > now:
                saved = unseal(row, settings, row.cached_token, "access")
                if saved.get("refresh_at") == as_utc(row.refresh_at).isoformat():
                    return SecretStr(saved["value"]), row.cached_token
            if not row.lease_until or as_utc(row.lease_until) <= now:
                row.lease_id = lease
                row.lease_until = now + timedelta(seconds=35)
                row.cached_token = row.refresh_at = None
                break
            if not row.lease_id:
                raise AuthenticationFailure("auth_rejected")
        sleep(min(0.05, max(0, deadline - monotonic())))
    else:
        raise AuthenticationFailure("auth_timeout")

    # No token-cache transaction is held during provider I/O.
    issued = utc_now()
    try:
        grant = acquire_grant(config, source.kind, settings, deadline)
        skew = min(30, grant.lifetime / 10)
        refresh_at = issued + timedelta(seconds=grant.lifetime - skew)
        if refresh_at <= utc_now():
            raise AuthenticationFailure("auth_expired")
        encrypted = seal(source, settings, {
            "value": grant.value, "refresh_at": refresh_at.isoformat(),
        }, "access")
    except (AuthenticationFailure, VaultUnavailable, RequestPolicyError):
        publish(db, source, lease, None, None)
        raise
    publish(db, source, lease, encrypted, refresh_at)
    return SecretStr(grant.value), encrypted


def authenticated_check(
    db: Session, profile: AuthProfile, settings: Settings, method: str,
    config: RequestConfig, expected_status: int, timeout_ms: int,
) -> Observation:
    deadline = monotonic() + timeout_ms / 1000
    try:
        url = approved_url(profile.url, settings.approved_urls)
        if profile.revoked_at or method not in profile.methods or config.authorization.credential_ref != profile.id:
            raise RequestPolicyError(UNAVAILABLE)
        credential = validation_credential(profile, settings)
        authorize_request(url, method, config, settings, credential)
        if profile.kind not in TOKEN_KINDS:
            return observe(
                profile.url, timeout_ms, settings.approved_urls, method=method, request_config=config,
                expected_status=expected_status, settings=settings, credential=credential,
            )
        return check_with_grant(db, profile, settings, method, config, expected_status, deadline)
    except AuthenticationFailure as error:
        return Observation(None, 0, error.code)
    except (VaultUnavailable, RequestPolicyError, TargetRejected):
        return Observation(None, 0, "auth_unavailable")


def check_with_grant(
    db: Session, profile: AuthProfile, settings: Settings, method: str,
    config: RequestConfig, expected_status: int, deadline: float,
) -> Observation:
    previous = None
    for attempt in range(2):
        secret, previous = reusable_token(db, profile, settings, deadline, previous)
        credential = StaticCredential(kind="bearer", url=profile.url, secret=secret)
        remaining = int((deadline - monotonic()) * 1000)
        if remaining <= 0:
            raise AuthenticationFailure("auth_timeout")
        result = observe(
            profile.url, remaining, settings.approved_urls, method=method, request_config=config,
            expected_status=expected_status, settings=settings, credential=credential,
        )
        if result.status_code != 401 or expected_status == 401 or result.error_type:
            return result
        if attempt or method not in {"GET", "HEAD"}:
            # Retire only the rejected revision. Never replay a write to learn its outcome.
            with cache_transaction(db) as cache:
                row = current_revision(cache, profile, lock=True)
                if row.cached_token == previous:
                    row.cached_token = row.refresh_at = None
            return result
    raise AuthenticationFailure("auth_rejected")
