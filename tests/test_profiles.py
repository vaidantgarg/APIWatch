import base64
from secrets import token_bytes

import pytest
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from backend import targets
from backend.config import get_settings
from backend.models import AuthProfile, Monitor, User, utc_now
from backend.request_config import RequestPolicyError
from backend.vault import VaultUnavailable, unseal
from backend.worker import observe_saved_monitor
from scripts.import_credentials import import_approved
from tests.support import SCENARIO_OPTIONS, SCENARIO_URL
from tests.test_configurable_requests import FIXTURE_SECRET, mock_http, settings_with_credential, streamed_response
from tests.test_mvp_api import register_and_login

ROUTE = "/auth-profiles"


@pytest.fixture
def configured(test_app):
    settings = SCENARIO_OPTIONS.model_copy(update={
        "profile_key": SecretStr(base64.b64encode(token_bytes(32)).decode()),
    })
    test_app.dependency_overrides[get_settings] = lambda: settings
    return settings


def verified(call, sessions, email="owner@example.com"):
    headers = register_and_login(call, email)
    with sessions.begin() as db:
        db.scalar(select(User).where(User.email == email)).email_verified_at = utc_now()
    return headers


def payload(**fields):
    return {"name": "Reader", "kind": "bearer", "url": SCENARIO_URL, "methods": ["GET"], "secret": FIXTURE_SECRET} | fields


def protected_monitor(identifier, kind="bearer"):
    return {
        "name": "Orders", "url": SCENARIO_URL, "intervalMinutes": 1,
        "requestConfig": {"authorization": {"kind": kind, "credentialRef": identifier}},
    }


def test_profile_isolation_and_revocation(call, sessions, configured):
    owner = verified(call, sessions)
    other = verified(call, sessions, "other@example.com")
    created = call("POST", ROUTE, headers=owner, json=payload())
    assert created.status_code == 201, created.text
    profile_id = created.json()["id"]
    path = f"{ROUTE}/{profile_id}"
    assert FIXTURE_SECRET not in created.text
    assert call("GET", ROUTE, headers=other).json() == []
    for verb in ["GET", "PUT", "DELETE"]:
        assert call(verb, path, headers=other, json=payload()).status_code == 404
    data = protected_monitor(profile_id)
    assert call("POST", "/monitors", headers=other, json=data).status_code == 422
    assert call("POST", "/monitors", headers=owner, json=data | {"method": "HEAD"}).status_code == 422
    response = call("POST", "/monitors", headers=owner, json=data)
    assert response.status_code == 201
    mid = response.json()["id"]
    route = f"/monitors/{mid}"
    with sessions() as db:
        stored = db.get(AuthProfile, profile_id)
        assert FIXTURE_SECRET.encode() not in stored.ciphertext
        stored.user_id += 1
        with pytest.raises(VaultUnavailable):
            unseal(stored, configured, stored.ciphertext)
    replacement = call("PUT", path, headers=owner, json=payload(secret="changed-fixture-secret"))
    assert replacement.json()["version"] == 2
    assert "changed-fixture-secret" not in replacement.text
    assert call("DELETE", path, headers=owner).status_code == 204
    assert call("PATCH", route, headers=owner, json={"name": "Edit"}).status_code == 422
    assert call("PATCH", route, headers=owner, json={"paused": True}).status_code == 200
    assert call("PATCH", route, headers=owner, json={"paused": False}).status_code == 422
    with sessions() as db:
        assert db.get(AuthProfile, profile_id).ciphertext is None
        assert observe_saved_monitor(db, db.get(Monitor, mid), configured).error_type == "auth_unavailable"


def test_verification_and_key_are_mandatory(call, sessions, configured, test_app):
    owner = register_and_login(call)
    assert call("POST", ROUTE, headers=owner, json=payload()).status_code == 403
    with sessions.begin() as db:
        db.scalar(select(User)).email_verified_at = utc_now()
    for fields in ({"url": "http://example.com/"}, {"kind": "basic"}, {"secret": "bad\r\n"},
                   {"methods": ["POST"]}, {"header_name": "Cookie", "kind": "api_key"}, {"extra": FIXTURE_SECRET}):
        response = call("POST", ROUTE, headers=owner, json=payload(**fields))
        assert response.status_code == 422 and FIXTURE_SECRET not in response.text
    test_app.dependency_overrides[get_settings] = lambda: SCENARIO_OPTIONS.model_copy(update={"profile_key": None})
    assert call("POST", ROUTE, headers=owner, json=payload()).status_code == 503


def test_legacy_requires_verified_operator_binding(call, sessions):
    settings = settings_with_credential()
    register_and_login(call)
    with sessions.begin() as db:
        owner = db.scalar(select(User))
        monitor = Monitor(
            user_id=owner.id, name="Legacy", expected_status=200, timeout_ms=5000, latency_threshold_ms=1000, url=SCENARIO_URL, interval_minutes=1,
            request_config=protected_monitor("workshop")["requestConfig"],
        )
        db.add(monitor)
        db.flush()
        assert observe_saved_monitor(db, monitor, settings).error_type == "auth_migration_required"
        with pytest.raises(RequestPolicyError):
            import_approved(db, settings, "workshop", owner.id, [monitor.id])
        owner.email_verified_at = utc_now()
        db.flush()
        with pytest.raises(RequestPolicyError):
            import_approved(db, settings, "workshop", owner.id, [monitor.id, 9999])
        assert monitor.auth_profile_id is None
        binding = import_approved(db, settings, "workshop", owner.id, [monitor.id])
        assert monitor.auth_profile_id == binding
        assert db.get(AuthProfile, binding).user_id == owner.id
        assert FIXTURE_SECRET not in repr(monitor.request_config)

def test_auth_probe_only_reads_and_never_echoes_response(call, configured, sessions, monkeypatch):

    owner = verified(call, sessions)
    profile_id = call("POST", ROUTE, headers=owner, json=payload()).json()["id"]
    received = []

    def respond(request):
        received.append(request.method)
        assert request.headers["Authorization"] == "Bearer " + FIXTURE_SECRET
        return streamed_response(401, FIXTURE_SECRET.encode())

    with monkeypatch.context() as transport:
        mock_http(transport, respond)
        result = call("POST", f"{ROUTE}/{profile_id}/test", headers=owner)
    assert result.status_code == 200 and result.json()["status"] == 401
    assert not result.json()["ok"] and FIXTURE_SECRET not in result.text
    assert received == ["GET"]
    other = verified(call, sessions, "second@example.com")
    assert call("POST", f"{ROUTE}/{profile_id}/test", headers=other).status_code == 404
    assert received == ["GET"]

@pytest.mark.parametrize("kind", ["bearer", "api_key", "basic"])
def test_static_probe_checks_outbound_header_and_rotation_only(call, sessions, configured, monkeypatch, kind):

    owner = verified(call, sessions)
    fields = {"username": "dummy-user"} if kind == "basic" else {}
    data = payload(kind=kind, **fields)
    response = call("POST", ROUTE, headers=owner, json=data)
    assert response.status_code == 201
    path = f"{ROUTE}/{response.json()['id']}"
    rotated = "test-only-replacement"
    assert call("PUT", path, headers=owner, json=data | {"secret": rotated}).status_code == 200

    def resource(request):
        assert request.method == "GET"
        if kind == "basic":
            assert request.headers["Authorization"] == "Basic " + base64.b64encode(("dummy-user:" + rotated).encode()).decode()
        elif kind == "api_key":
            assert request.headers["X-API-Key"] == rotated
        else:
            assert request.headers["Authorization"] == "Bearer " + rotated
        return streamed_response(200, rotated.encode())

    mock_http(monkeypatch, resource)
    probe = call("POST", path + "/test", headers=owner)
    assert probe.json()["ok"] and rotated not in probe.text
    assert rotated not in call("GET", ROUTE, headers=owner).text


def test_invalid_fields_are_redacted_and_binding_fails_before_network(call, sessions, configured, monkeypatch):

    owner = verified(call, sessions)
    other = verified(call, sessions, "different@example.com")
    first = call("POST", ROUTE, headers=owner, json=payload()).json()["id"]
    second = call("POST", ROUTE, headers=other, json=payload()).json()["id"]
    hostile = call("POST", ROUTE, headers=owner, json=payload(name=FIXTURE_SECRET))
    assert hostile.status_code == 422 and FIXTURE_SECRET not in hostile.text
    assert call("POST", ROUTE, headers=owner, json=payload()).status_code == 409
    record = call("POST", "/monitors", headers=owner, json=protected_monitor(first)).json()["id"]
    path = f"/monitors/{record}"
    assert call("PATCH", path, headers=owner, json=protected_monitor(second)).status_code == 422
    assert call("POST", f"{ROUTE}/{second}/test", headers=owner).status_code == 404
    monkeypatch.setattr(targets, "resolve_public", lambda *_: pytest.fail("Access must fail before DNS"))
    with sessions() as db:
        monitor = db.get(Monitor, record)
        db.expunge(monitor)
        monitor.auth_profile_id = second
        monitor.request_config = protected_monitor(second)["requestConfig"]
        assert observe_saved_monitor(db, monitor, configured).error_type == "auth_unavailable"
        if db.get_bind().dialect.name == "postgresql":
            with pytest.raises(IntegrityError), db.begin_nested():
                db.execute(update(Monitor).where(Monitor.id == record).values(auth_profile_id=second))



def test_vault_tamper_and_wrong_keys_do_not_send(call, sessions, configured, monkeypatch):

    owner = verified(call, sessions)
    pid = call("POST", ROUTE, headers=owner, json=payload()).json()["id"]
    mid = call("POST", "/monitors", headers=owner, json=protected_monitor(pid)).json()["id"]
    monkeypatch.setattr(targets, "resolve_public", lambda *_: pytest.fail("Must stop before networking"))
    with sessions() as db:
        item = db.get(AuthProfile, pid)
        monitor = db.get(Monitor, mid)
        mismatched = configured.model_copy(update={"profile_key_version": configured.profile_key_version + 1})
        assert observe_saved_monitor(db, monitor, mismatched).error_type == "auth_unavailable"
    with sessions.begin() as db:
        item = db.get(AuthProfile, pid)
        item.ciphertext = item.ciphertext[:-1] + bytes([item.ciphertext[-1] ^ 1])
    with sessions() as db:
        assert observe_saved_monitor(db, db.get(Monitor, mid), configured).error_type == "auth_unavailable"
