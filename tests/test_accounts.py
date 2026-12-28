import asyncio
from datetime import timedelta
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from pydantic import ValidationError
import pytest
from sqlalchemy import select, update

from backend.auth import account_mailer
from backend.config import Settings, get_settings
from backend.models import User, as_utc, utc_now
from tests.support import SCENARIO_OPTIONS

EMAIL = "account@example.com"
PASSWORD = "original-test-password"
NEW_PASSWORD = "updated-test-password"


def register(call, email=EMAIL):
    response = call("POST", "/auth/register", json={"email": email, "name": "Test Owner", "password": PASSWORD})
    assert response.status_code == 201


def login(call, password=PASSWORD, email=EMAIL):
    return call("POST", "/auth/login", json={"email": email, "password": password})


def credentials(call, email=EMAIL):
    return {"Authorization": f"Bearer {login(call, email=email).json()['access_token']}"}


@pytest.fixture
def mailbox(test_app):
    messages = []
    test_app.dependency_overrides[get_settings] = lambda: SCENARIO_OPTIONS.model_copy(update={
        "public_app_origin": Settings(_env_file=None, public_app_origin="https://watch.example.com").public_app_origin,
        "smtp_from": "support@example.com",
    })
    test_app.dependency_overrides[account_mailer] = lambda: messages.append
    return messages


def request_reset(call, email=EMAIL):
    return call("POST", "/auth/forgot-password", json={"email": email})


def reset_token(message):
    link = next(line for line in message.get_content().splitlines() if line.startswith("https://"))
    parsed = urlsplit(link)
    assert (parsed.netloc, parsed.path, parsed.query) == ("watch.example.com", "/reset-password", "")
    return parse_qs(parsed.fragment)["token"][0]


def test_profile_is_owner_scoped_and_preserves_email(call):
    register(call)
    other_email = "other@example.com"
    register(call, other_email)
    owner = credentials(call)
    other = credentials(call, other_email)
    assert call("PATCH", "/auth/me", json={"name": "Unauthenticated"}).status_code == 401
    assert call("PATCH", "/auth/me", headers=owner, json={"name": " "}).status_code == 422
    assert call("PATCH", "/auth/me", headers=owner, json={"name": "Owner", "email": other_email}).status_code == 422
    response = call("PATCH", "/auth/me", headers=owner, json={"name": "  Updated Owner  "})
    assert response.status_code == 200
    assert response.json()["email"] == EMAIL
    assert call("GET", "/auth/me", headers=owner).json()["name"] == "Updated Owner"
    assert call("GET", "/auth/me", headers=other).json()["name"] == "Test Owner"


def test_reset_does_not_reveal_accounts_and_revokes_sessions(call, mailbox, sessions):
    register(call)
    existing_session = credentials(call)
    known = request_reset(call)
    unknown = request_reset(call, "missing@example.com")
    repeated = request_reset(call)
    assert known.status_code == unknown.status_code == repeated.status_code == 202
    assert known.json() == unknown.json() == repeated.json()
    assert len(mailbox) == 1
    token = reset_token(mailbox[0])
    assert mailbox[0]["To"] == EMAIL
    with sessions() as db:
        digest = db.scalar(select(User.reset_token_digest))
    assert len(digest) == 64 and token != digest and token not in known.text
    assert call("GET", "/auth/me", headers=existing_session).status_code == 200
    assert call("POST", "/auth/reset-password", json={"token": token, "password": "short"}).status_code == 422
    assert call("POST", "/auth/reset-password", json={"token": "a" * 43, "password": NEW_PASSWORD}).status_code == 400
    payload = {"token": token, "password": NEW_PASSWORD}
    assert call("POST", "/auth/reset-password", json=payload).status_code == 204
    assert call("POST", "/auth/reset-password", json=payload).status_code == 400
    assert call("GET", "/auth/me", headers=existing_session).status_code == 401
    assert login(call).status_code == 401
    assert login(call, NEW_PASSWORD).status_code == 200
    assert mailbox[-1]["Subject"] == "Your APIWatch password changed"


def test_expired_reset_link_and_link_replacement(call, mailbox, sessions):
    register(call)
    request_reset(call)
    expired = reset_token(mailbox[0])
    with sessions.begin() as db:
        db.execute(update(User).values(reset_expires_at=utc_now() - timedelta(seconds=1)))
    assert call("POST", "/auth/reset-password", json={"token": expired, "password": NEW_PASSWORD}).status_code == 400
    request_reset(call)
    assert len(mailbox) == 2 and reset_token(mailbox[1]) != expired
    assert call("POST", "/auth/reset-password", json={"token": expired, "password": NEW_PASSWORD}).status_code == 400
    assert login(call).status_code == 200


def test_password_change_requires_current_password_and_invalidates_pending_reset(call, mailbox):
    register(call)
    owner = credentials(call)
    request_reset(call)
    payload = {"current_password": PASSWORD, "password": NEW_PASSWORD}
    assert call("POST", "/auth/me/password", json=payload).status_code == 401
    assert call("POST", "/auth/me/password", headers=owner, json={**payload, "current_password": "wrong"}).status_code == 400
    assert call("POST", "/auth/me/password", headers=owner, json={**payload, "password": PASSWORD}).status_code == 400
    assert call("POST", "/auth/me/password", headers=owner, json=payload).status_code == 204
    assert call("GET", "/auth/me", headers=owner).status_code == 401
    assert call("POST", "/auth/reset-password", json={
        "token": reset_token(mailbox[0]), "password": PASSWORD,
    }).status_code == 400
    assert login(call, NEW_PASSWORD).status_code == 200


def test_mail_failure_is_generic_and_keeps_password_usable(call, test_app, mailbox, caplog):
    register(call)
    delivery = Mock(side_effect=OSError("private SMTP diagnostic"))
    test_app.dependency_overrides[account_mailer] = lambda: delivery
    response = request_reset(call)
    assert response.status_code == 202
    delivery.assert_called_once()
    assert "private SMTP diagnostic" not in caplog.text
    assert login(call).status_code == 200


@pytest.mark.parametrize("origin", ["http://watch.example.com", "https://watch.example.com/login", "https://u:p@watch.example.com"])
def test_recovery_origin_must_be_trusted_and_use_https(origin):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, public_app_origin=origin)


def test_reset_email_matches_token_lifetime(call, mailbox, monkeypatch, sessions):
    register(call)
    lifetime = timedelta(minutes=17)
    monkeypatch.setattr("backend.account_security.RESET_LIFETIME", lifetime)
    earliest_expiry = utc_now() + lifetime
    request_reset(call)
    latest_expiry = utc_now() + lifetime

    assert "17 minutes" in mailbox[0].get_content()
    with sessions() as db:
        expiry = db.scalar(select(User.reset_expires_at))
    assert earliest_expiry <= as_utc(expiry) <= latest_expiry


def test_missing_recovery_origin_is_logged_once_without_address(test_app, call, caplog):
    settings = Settings(
        _env_file=None, smtp_host="smtp.example.com", smtp_from="private@example.com",
        public_app_origin=None, smtp_username="", smtp_password=None,
    )
    test_app.dependency_overrides[get_settings] = lambda: settings

    async def start_and_stop():
        async with test_app.router.lifespan_context(test_app):
            pass

    asyncio.run(start_and_stop())
    for _ in range(2):
        response = request_reset(call)
        assert response.status_code == 202
        assert "APIWATCH" not in response.text
    assert caplog.text.count("APIWATCH_PUBLIC_APP_ORIGIN") == 1
    assert settings.smtp_from not in caplog.text
    assert EMAIL not in caplog.text

def test_claim_requires_mailbox_and_revokes_old_sessions(call, mailbox, sessions):
    register(call)
    old = credentials(call)
    for address in (EMAIL, "absent@example.com", EMAIL):
        reply = call("POST", "/auth/request-verification", json={"email": address})
        assert reply.status_code == 202
    assert len(mailbox) == 1
    link = next(line for line in mailbox[0].get_content().splitlines() if line.startswith("https://"))
    token = parse_qs(urlsplit(link).fragment)["token"][0]
    with sessions() as db:
        assert token not in db.scalar(select(User.verification_digest))
    assert call("POST", "/auth/verify-email", json={"token": token, "password": PASSWORD}).status_code == 400
    payload = {"token": token, "password": NEW_PASSWORD}
    assert call("POST", "/auth/verify-email", json=payload).status_code == 204
    assert call("POST", "/auth/verify-email", json=payload).status_code == 400
    assert call("GET", "/auth/me", headers=old).status_code == 401
    assert login(call).status_code == 401
    assert login(call, NEW_PASSWORD).status_code == 200


def test_expired_verification_cannot_claim(call, mailbox, sessions):
    register(call)
    call("POST", "/auth/request-verification", json={"email": EMAIL})
    token = mailbox[0].get_content().split("#token=")[1].split()[0]
    with sessions.begin() as db:
        db.execute(update(User).values(verification_expires_at=utc_now() - timedelta(seconds=1)))
    assert call("POST", "/auth/verify-email", json={"token": token, "password": NEW_PASSWORD}).status_code == 400
    assert login(call).status_code == 200
