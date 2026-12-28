"""Metadata access, destination policy and write-only profile operations."""
import json
from secrets import token_hex
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import Settings, StaticCredential
from backend.models import AuthProfile, User, utc_now
from backend.request_config import Authorization, Method, RequestConfig, RequestPolicyError, authorize_request
from backend.targets import approved_url
from backend.token_endpoint import TOKEN_KINDS, TokenInput, token_request
from backend.vault import seal, unseal

UNAVAILABLE = "The credential reference is unavailable for this account, endpoint, method or authentication type."


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=False)

    name: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9 _.-]+$")
    kind: Literal["bearer", "basic", "api_key", "dynamic", "oauth2"]
    url: str = Field(max_length=2048)
    methods: list[Method] = Field(min_length=1, max_length=5)
    secret: SecretStr | None = Field(default=None, min_length=1, max_length=2048)
    token: TokenInput | None = None
    username: SecretStr | None = Field(default=None, max_length=256)
    header_name: str = Field(default="X-API-Key", max_length=128)


def require_verified(user: User) -> None:
    if user.email_verified_at is None:
        raise RequestPolicyError("The profile is unavailable. Verify your email first.")


def owned_profile(db: Session, user_id: int, profile_id: str, *, lock: bool = False) -> AuthProfile | None:
    query = select(AuthProfile).where(AuthProfile.user_id == user_id, AuthProfile.id == profile_id)
    if lock:
        query = query.with_for_update()
    return db.scalar(query.execution_options(populate_existing=True))


def available_profile(
    db: Session, owner: User, reference: Authorization, url: str, method: str,
) -> AuthProfile:
    require_verified(owner)
    profile = owned_profile(db, owner.id, reference.credential_ref or "")
    if (
        profile is None or profile.revoked_at is not None or not profile.ciphertext
        or profile.kind != reference.kind or profile.url != url or method not in profile.methods
    ):
        raise RequestPolicyError(UNAVAILABLE)
    return profile


def static_credential(profile: AuthProfile, settings: Settings) -> StaticCredential:
    if not profile.ciphertext:
        raise RequestPolicyError(UNAVAILABLE)
    contents = unseal(profile, settings, profile.ciphertext)
    try:
        return StaticCredential(url=profile.url, kind=profile.kind, **contents)
    except (ValidationError, TypeError):
        raise RequestPolicyError(UNAVAILABLE) from None


def validation_credential(profile: AuthProfile, settings: Settings) -> StaticCredential:
    if profile.kind in TOKEN_KINDS:
        config = token_configuration(profile, settings)
        token_request(config, profile.kind, settings)
        # Policy checks never need to contact an identity provider.
        return StaticCredential(kind="bearer", url=profile.url, secret=SecretStr("policy-only"))
    return static_credential(profile, settings)


def token_configuration(profile: AuthProfile, settings: Settings) -> TokenInput:
    if not profile.ciphertext:
        raise RequestPolicyError(UNAVAILABLE)
    try:
        return TokenInput.model_validate(unseal(profile, settings, profile.ciphertext))
    except ValidationError:
        raise RequestPolicyError(UNAVAILABLE) from None


def clear_cache(profile: AuthProfile) -> None:
    profile.cached_token = profile.refresh_at = None
    profile.lease_id = profile.lease_until = None


def protected_fields(data: ProfileInput, url: str, settings: Settings) -> tuple[StaticCredential, dict]:
    if data.kind in TOKEN_KINDS:
        if not data.token or data.secret is not None or data.username is not None:
            raise RequestPolicyError("Specify a token endpoint instead of a static credential.")
        token_request(data.token, data.kind, settings)
        return StaticCredential(url=url, kind="bearer", secret=SecretStr("policy-only")), data.token.encryption_input()
    if data.kind != "api_key" and data.header_name != "X-API-Key":
        raise RequestPolicyError("Only API keys accept a custom header name.")
    if data.token is not None or not data.secret:
        raise RequestPolicyError("Enter the static credential.")
    if data.kind != "basic" and data.username is not None:
        raise RequestPolicyError("Only Basic authentication accepts a username.")
    credential = StaticCredential(
        kind=data.kind, url=url, secret=data.secret, username=data.username, header_name=data.header_name,
    )
    return credential, {
        "secret": data.secret.get_secret_value(),
        "username": data.username.get_secret_value() if data.username else None,
        "header_name": data.header_name,
    }


def reject_secret_metadata(data: ProfileInput, contents: dict) -> None:
    # Only metadata is visible after a save. Detect accidental copies into public fields.
    for field in ("secret", "username", "client_secret", "client_id", "scope", "headers", "payload"):
        original = contents.get(field)
        if not original:
            continue
        candidates = [original]
        if field in {"headers", "payload"}:
            candidates.extend(value for value in json.loads(original).values() if isinstance(value, str))
        if any(len(value) >= 8 and (value in data.name or value in data.url) for value in candidates):
            raise RequestPolicyError("Remove sensitive data from the label and destination.")


def configure_profile(profile: AuthProfile, data: ProfileInput, settings: Settings) -> None:
    url = approved_url(data.url, settings.approved_urls)
    if url.scheme != "https" or not data.name.strip() or len(data.methods) != len(set(data.methods)):
        raise RequestPolicyError("Provide a name, an approved HTTPS URL and distinct methods.")
    if profile.version and (profile.url != str(url) or profile.kind != data.kind):
        raise RequestPolicyError("Create a new profile to change the endpoint or authentication type.")
    credential, contents = protected_fields(data, str(url), settings)
    reject_secret_metadata(data, contents)
    config = RequestConfig(authorization=Authorization(kind=data.kind, credential_ref=profile.id))
    for method in data.methods:
        authorize_request(url, method, config, settings, credential)
    clear_cache(profile)
    profile.name = data.name.strip()
    profile.url = str(url)
    profile.kind = data.kind
    profile.methods = data.methods
    profile.key_version = settings.profile_key_version
    profile.version = (profile.version or 0) + 1
    profile.ciphertext = seal(profile, settings, contents)


def new_profile(owner: User, data: ProfileInput, settings: Settings) -> AuthProfile:
    require_verified(owner)
    profile = AuthProfile(id=token_hex(16), user_id=owner.id)
    configure_profile(profile, data, settings)
    return profile


def revoke(profile: AuthProfile) -> None:
    if not profile.revoked_at:
        clear_cache(profile)
        profile.ciphertext = None
        profile.revoked_at = utc_now()
        profile.version += 1
