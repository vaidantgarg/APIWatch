"""HTTP entry points for private authentication profiles."""
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.auth import CurrentUser
from backend.db import AppSettings, Database
from backend.models import AuthProfile
from backend.profile_service import (
    ProfileInput, configure_profile, new_profile, owned_profile, require_verified, revoke,
)
from backend.request_config import Authorization, RequestConfig, RequestPolicyError
from backend.targets import TargetRejected
from backend.token_provider import authenticated_check
from backend.vault import VaultUnavailable

router = APIRouter(prefix="/api/auth-profiles", tags=["authentication profiles"])
ProfileId = Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")]


class ProfileView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    kind: str
    url: str
    methods: list[str]
    version: int
    revoked_at: datetime | None
    updated_at: datetime


def require_owner(user: CurrentUser) -> None:
    try:
        require_verified(user)
    except RequestPolicyError as error:
        raise HTTPException(403, "Verify your email to manage authentication profiles.") from error


def lookup(db: Database, user: CurrentUser, profile_id: str, *, lock: bool = False) -> AuthProfile:
    require_owner(user)
    profile = owned_profile(db, user.id, profile_id, lock=lock)
    if not profile:
        raise HTTPException(404, "Authentication profile not found.")
    return profile


def save_profile(db: Database, user: CurrentUser, data: ProfileInput, settings: AppSettings,
                 profile: AuthProfile | None = None) -> AuthProfile:
    try:
        if profile is None:
            profile = new_profile(user, data, settings)
            db.add(profile)
        else:
            if profile.revoked_at:
                raise HTTPException(409, "This profile was revoked. Choose another profile.")
            configure_profile(profile, data, settings)
        db.commit()
        return profile
    except (RequestPolicyError, TargetRejected) as error:
        raise HTTPException(422, str(error)) from error
    except VaultUnavailable:
        raise HTTPException(503, "Profile encryption is unavailable. Contact the operator.") from None
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Choose a unique profile name.") from None


@router.get("", response_model=list[ProfileView])
def list_profiles(db: Database, user: CurrentUser) -> list[AuthProfile]:
    require_owner(user)
    return list(db.scalars(select(AuthProfile).where(AuthProfile.user_id == user.id).order_by(AuthProfile.name)))


@router.post("", response_model=ProfileView, status_code=201)
def create_profile(data: ProfileInput, db: Database, user: CurrentUser, settings: AppSettings) -> AuthProfile:
    require_owner(user)
    return save_profile(db, user, data, settings)


@router.get("/{profile_id}", response_model=ProfileView)
def read_profile(profile_id: ProfileId, db: Database, user: CurrentUser) -> AuthProfile:
    return lookup(db, user, profile_id)


@router.put("/{profile_id}", response_model=ProfileView)
def replace_profile(
    profile_id: ProfileId, data: ProfileInput, db: Database, user: CurrentUser, settings: AppSettings,
) -> AuthProfile:
    return save_profile(db, user, data, settings, lookup(db, user, profile_id, lock=True))


@router.delete("/{profile_id}", status_code=204)
def revoke_profile(profile_id: ProfileId, db: Database, user: CurrentUser) -> None:
    revoke(lookup(db, user, profile_id, lock=True))
    db.commit()


AUTH_MESSAGES = {
    "auth_unavailable": "Check the approval list, profile status and encryption settings.",
    "auth_expired": "The provider returned an expired token. Check its lifetime.",
    "auth_timeout": "The identity provider timed out. Try again later.",
    "auth_connection": "The identity provider could not be reached or returned an error.",
    "auth_rejected": "The provider rejected this login. Check credentials and permissions before retrying.",
    "auth_invalid_response": "Check the access token field, token type and expiration field.",
}


class AuthenticationOutcome(BaseModel):
    ok: bool
    message: str
    status: int | None = None


@router.post("/{profile_id}/test")
def test_authentication(profile_id: ProfileId, db: Database, user: CurrentUser, settings: AppSettings) -> AuthenticationOutcome:
    profile = lookup(db, user, profile_id)
    if profile.revoked_at:
        raise HTTPException(409, "This profile was revoked.")
    method = next((item for item in ("HEAD", "GET") if item in profile.methods), None)
    if not method:
        raise HTTPException(422, "Testing requires an authorized HEAD or GET. No write was sent.")
    config = RequestConfig(authorization=Authorization(kind=profile.kind, credential_ref=profile.id))
    result = authenticated_check(db, profile, settings, method, config, 200, 5000)
    status = result.status_code
    if result.error_type in AUTH_MESSAGES:
        return AuthenticationOutcome(ok=False, message=AUTH_MESSAGES[result.error_type])
    if result.error_type:
        return AuthenticationOutcome(ok=False, message="Cannot test the approved destination. Check policy and connectivity.")
    if status in {401, 403}:
        return AuthenticationOutcome(ok=False, status=status, message="Credentials rejected or permission denied.")
    if status is not None and 200 <= status < 300:
        return AuthenticationOutcome(ok=True, status=status, message="Endpoint accepted the request. Confirm it requires authentication.")
    return AuthenticationOutcome(ok=False, status=status, message="The endpoint returned an unexpected status.")
