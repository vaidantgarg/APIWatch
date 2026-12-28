"""Operator-only import. Each invocation approves an explicit set of legacy monitors."""
import argparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.db import session_factory
from backend.models import Monitor, User
from backend.profile_service import ProfileInput, new_profile
from backend.request_config import RequestConfig, RequestPolicyError, authorize_request
from backend.targets import approved_url


def import_approved(db: Session, settings: Settings, reference: str, user_id: int, ids: list[int]) -> str:
    owner = db.scalar(select(User).where(User.id == user_id).with_for_update())
    legacy = settings.monitor_credentials.get(reference)
    if (
        not owner or not owner.email_verified_at or not legacy or not ids
        or owner.email.casefold() != legacy.owner_email.casefold()
    ):
        raise RequestPolicyError("Verified account and legacy configuration must agree.")
    monitors = list(db.scalars(select(Monitor).where(
        Monitor.id.in_(ids), Monitor.user_id == owner.id, Monitor.auth_profile_id.is_(None),
        Monitor.archived_at.is_(None),
    ).order_by(Monitor.id).with_for_update()))
    if len(monitors) != len(set(ids)):
        raise RequestPolicyError("Check monitor ownership and migration status.")
    target = approved_url(legacy.url, settings.approved_urls)
    for monitor in monitors:
        config = RequestConfig.model_validate(monitor.request_config)
        if config.authorization.credential_ref != reference or monitor.url != str(target):
            raise RequestPolicyError("Legacy monitor binding does not match.")
        authorize_request(target, monitor.method, config, settings, legacy)
    profile = new_profile(owner, ProfileInput(
        name=reference, url=legacy.url, kind=legacy.kind, methods=sorted({item.method for item in monitors}),
        username=legacy.username if legacy.kind == "basic" else None, header_name=legacy.header_name,
        secret=legacy.secret,
    ), settings)
    db.add(profile)
    db.flush()
    for monitor in monitors:
        config = RequestConfig.model_validate(monitor.request_config)
        config.authorization.credential_ref = profile.id
        monitor.request_config = config.model_dump(mode="json")
        monitor.auth_profile_id = profile.id
    return profile.id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner-id", type=int, required=True)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--monitor-ids", type=int, nargs="+", required=True)
    parser.add_argument("--approve", action="store_true", required=True)
    args = parser.parse_args()
    try:
        settings = get_settings()
        with session_factory(settings.postgres_url()).begin() as db:
            profile_id = import_approved(db, settings, args.reference, args.owner_id, args.monitor_ids)
    except Exception as error:
        parser.exit(1, f"Import blocked ({type(error).__name__}). Check ownership, approval and configuration.\n")
    print("Imported profile", profile_id)


if __name__ == "__main__":
    main()
