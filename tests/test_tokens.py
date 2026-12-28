import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import os
from threading import Event, Lock
from time import monotonic

import httpx
import pytest
from sqlalchemy import select

from backend import targets
from backend.config import get_settings
from backend.models import AuthProfile, Monitor, utc_now
from backend.token_endpoint import AuthenticationFailure, TokenInput, parse_grant
from backend.token_provider import reusable_token
from backend.worker import observe_saved_monitor
from tests.support import SCENARIO_URL
from tests.test_configurable_requests import FIXTURE_SECRET, mock_http, streamed_response
from tests.test_profiles import ROUTE, configured, protected_monitor, verified

LOGIN = "https://example.com/login"
DUMMY = "dummy-access-for-tests"


@pytest.fixture
def provider_settings(test_app, configured):
    settings = configured.model_copy(update={
        "approved_auth_urls": [LOGIN],
        "approved_write_methods": {LOGIN: ["POST"], SCENARIO_URL: ["POST"]},
    })
    test_app.dependency_overrides[get_settings] = lambda: settings
    return settings


def dynamic_fields(kind="dynamic"):
    if kind == "oauth2":
        return {"endpoint": LOGIN, "client_id": "client", "client_secret": FIXTURE_SECRET, "scope": "orders.read"}
    return {
        "endpoint": LOGIN, "token_path": "data.token", "expiry_path": "data.seconds",
        "headers": json.dumps({"X-Test": "test-only"}),
        "payload": json.dumps({"password": FIXTURE_SECRET}),
    }


def saved_profile(call, sessions, kind="dynamic", method="GET"):
    owner = verified(call, sessions)
    body = {
        "kind": kind, "url": SCENARIO_URL, "name": "Reader", "methods": [method], "token": dynamic_fields(kind),
    }
    result = call("POST", ROUTE, headers=owner, json=body)
    assert result.status_code == 201, result.text
    assert FIXTURE_SECRET not in result.text and LOGIN not in result.text
    pid = result.json()["id"]
    saved = call("POST", "/monitors", headers=owner, json=protected_monitor(pid, kind) | {"method": method})
    assert saved.status_code == 201, saved.text
    assert FIXTURE_SECRET not in saved.text
    return owner, pid, saved.json()["id"]


def check(sessions, mid, settings):
    with sessions.begin() as db:
        return observe_saved_monitor(db, db.get(Monitor, mid), settings)


def grant_response(value=DUMMY):
    return streamed_response(200, json.dumps({
        "data": {"token": value, "seconds": 300},
        "access_token": value, "expires_in": 300, "token_type": "Bearer",
    }).encode())


@pytest.mark.parametrize("kind", ["dynamic", "oauth2"])
def test_provider_credentials_cache_expiry_and_probe(call, sessions, provider_settings, monkeypatch, kind):
    owner, pid, mid = saved_profile(call, sessions, kind)
    paths = []

    def respond(request):
        paths.append(request.url.path)
        assert request.headers["Host"] == "example.com"
        assert request.extensions["sni_hostname"] == "example.com"
        assert request.url.host != "example.com"
        if request.url.path == "/login":
            assert request.method == "POST"
            if kind == "oauth2":
                basic = base64.b64encode(("client:" + FIXTURE_SECRET).encode()).decode()
                assert request.headers["Authorization"] == "Basic " + basic
                assert request.content == b"grant_type=client_credentials&scope=orders.read"
            else:
                assert request.headers["X-Test"] == "test-only"
                assert json.loads(request.content)["password"] == FIXTURE_SECRET
            return grant_response()
        assert request.headers["Authorization"] == "Bearer " + DUMMY
        assert FIXTURE_SECRET not in str(request.headers)
        return streamed_response(200, DUMMY.encode())

    mock_http(monkeypatch, respond)
    probe = call("POST", f"{ROUTE}/{pid}/test", headers=owner)
    assert probe.json()["ok"] and DUMMY not in probe.text
    assert check(sessions, mid, provider_settings).status_code == 200
    assert paths == ["/login", "/health", "/health"]
    with sessions.begin() as db:
        stored = db.get(AuthProfile, pid)
        assert DUMMY.encode() not in stored.cached_token and FIXTURE_SECRET.encode() not in stored.ciphertext
        stored.refresh_at = utc_now() - timedelta(seconds=1)
    assert check(sessions, mid, provider_settings).status_code == 200
    assert paths.count("/login") == 2
    restricted = provider_settings.model_copy(update={"approved_auth_urls": []})
    assert check(sessions, mid, restricted).error_type == "auth_unavailable"
    assert len(paths) == 5


@pytest.mark.parametrize("method", ["GET", "HEAD", "POST", "PUT", "PATCH"])
def test_unauthorized_only_retries_reads_once(call, sessions, provider_settings, monkeypatch, method):
    provider_settings.approved_write_methods[SCENARIO_URL] = ["POST", "PUT", "PATCH"]
    owner, pid, mid = saved_profile(call, sessions, method=method)
    paths = []

    def respond(request):
        paths.append(request.url.path)
        if request.url.path == "/login":
            return grant_response()
        assert request.method == method
        return streamed_response(401)

    mock_http(monkeypatch, respond)
    result = check(sessions, mid, provider_settings)
    assert result.status_code == 401
    expected = 2 if method in {"GET", "HEAD"} else 1
    assert paths == ["/login", "/health"] * expected
    if expected == 1:
        assert call("POST", f"{ROUTE}/{pid}/test", headers=owner).status_code == 422
        assert len(paths) == 2


@pytest.mark.parametrize(("status", "body", "code"), [
    (401, b"private detail", "auth_rejected"),
    (302, b"redirect", "auth_connection"),
    (200, b"invalid", "auth_invalid_response"),
    (200, b"x" * 32769, "auth_invalid_response"),
    (200, b'{"data":{"token":"valid","seconds":0}}', "auth_expired"),
    (200, b'{"data":{"token":"valid","seconds":true}}', "auth_invalid_response"),
])
def test_login_failure_never_reaches_target(call, sessions, provider_settings, monkeypatch, status, body, code):
    _, _, mid = saved_profile(call, sessions)
    paths = []

    def respond(request):
        paths.append(request.url.path)
        return streamed_response(status, body, headers={"Location": SCENARIO_URL})

    mock_http(monkeypatch, respond)
    result = check(sessions, mid, provider_settings)
    assert result.error_type == code and result.status_code is None
    assert paths == ["/login"]


@pytest.mark.parametrize("changes", [
    {"endpoint": "https://example.com/elsewhere"}, {"endpoint": "https://127.0.0.1/token"},
    {"method": "PUT"}, {"headers": '{"Host":"example.com"}'}, {"method": "GET"},
    {"token_path": "data..token"}, {"payload": "not-json"}, {"lifetime": -1},
])
def test_token_policy_before_network(call, sessions, provider_settings, changes, monkeypatch):
    monkeypatch.setattr(targets, "resolve_public", lambda *args: pytest.fail("No network allowed"))
    owner = verified(call, sessions)
    response = call("POST", ROUTE, headers=owner, json={
        "kind": "dynamic", "name": "Example", "methods": ["GET"], "url": SCENARIO_URL,
        "token": dynamic_fields() | changes,
    })
    assert response.status_code == 422 and FIXTURE_SECRET not in response.text


def test_provider_response_type_boundaries():
    config = TokenInput(endpoint=LOGIN, lifetime=60)
    for value in [None, "", "bad\nheader", "x" * 2049, ["dummy"]]:
        with pytest.raises(AuthenticationFailure):
            parse_grant(json.dumps({"access_token": value}).encode(), config, "dynamic")
    assert parse_grant(b'{"access_token":"valid","expires_in":200}', config, "dynamic").lifetime == 60
    with pytest.raises(AuthenticationFailure):
        parse_grant(b'{"access_token":"valid"}', config, "oauth2")


@pytest.mark.skipif(not os.environ.get("APIWATCH_TEST_POSTGRES_URL"), reason="requires isolated PostgreSQL")
def test_concurrent_renewal_has_one_provider_call(call, sessions, provider_settings, monkeypatch):
    from backend import token_provider

    _, pid, _ = saved_profile(call, sessions)
    entered = Event()
    release = Event()
    guard = Lock()
    grants = []

    def grant(*args):
        with guard:
            grants.append(1)
        entered.set()
        assert release.wait(5)
        return parse_grant(b'{"access_token":"controlled","expires_in":60}', TokenInput(endpoint=LOGIN), "dynamic")

    monkeypatch.setattr(token_provider, "acquire_grant", grant)

    def consume():
        with sessions() as db:
            profile = db.get(AuthProfile, pid)
            token, _ = reusable_token(db, profile, provider_settings, monotonic() + 6)
            return token.get_secret_value()

    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(consume)
        assert entered.wait(5)
        others = [pool.submit(consume) for _ in range(2)]
        release.set()
        assert [task.result(timeout=8) for task in [first, *others]] == ["controlled"] * 3
    assert len(grants) == 1

def test_rotation_and_revocation_discard_cached_grants(call, sessions, provider_settings, monkeypatch):
    owner, pid, mid = saved_profile(call, sessions)
    logins = []

    def respond(request):
        if request.url.path == "/login":
            logins.append(1)
            return grant_response("first" if len(logins) == 1 else "second")
        assert request.headers["Authorization"] == ("Bearer first" if len(logins) == 1 else "Bearer second")
        return streamed_response(200)

    mock_http(monkeypatch, respond)
    assert check(sessions, mid, provider_settings).status_code == 200
    changed = {"kind": "dynamic", "url": SCENARIO_URL, "name": "Rotated", "methods": ["GET"],
               "token": dynamic_fields() | {"payload": '{"password":"rotated-only-fixture"}'}}
    route = f"{ROUTE}/{pid}"
    assert call("PUT", route, headers=owner, json=changed).status_code == 200
    with sessions() as db:
        assert db.get(AuthProfile, pid).cached_token is None
    assert check(sessions, mid, provider_settings).status_code == 200
    assert call("DELETE", route, headers=owner).status_code == 204
    with sessions() as db:
        assert db.get(AuthProfile, pid).cached_token is None
    assert check(sessions, mid, provider_settings).error_type == "auth_unavailable"
    assert len(logins) == 2


def test_plaintext_never_appears_on_errors_history_or_metrics(call, sessions, provider_settings, monkeypatch, caplog):
    from backend.worker import check_monitor

    owner, _, mid = saved_profile(call, sessions)
    for minute in range(2):
        with monkeypatch.context() as network:
            mock_http(network, lambda _: streamed_response(403, FIXTURE_SECRET.encode()))
            with sessions.begin() as db:
                assert check_monitor(db, mid, utc_now() + timedelta(minutes=minute), provider_settings)
    query = {"end": (utc_now() + timedelta(minutes=5)).isoformat()}
    metrics = call("GET", f"/monitors/{mid}/metrics", headers=owner, params=query)
    history = call("GET", f"/monitors/{mid}/checks", headers=owner, params=query)
    assert metrics.json()["authenticationFailures"] == 2
    assert metrics.json()["uptime"] == 0 and metrics.json()["completed"] == 2
    assert call("GET", "/incidents", headers=owner, params=query).json() == []
    assert call("GET", "/notifications", headers=owner).json() == []
    assert FIXTURE_SECRET not in history.text + metrics.text + caplog.text


def test_auth_provider_rejection_stops_before_transport(
    call, sessions, provider_settings, monkeypatch,
):
    from backend.targets import TargetRejected

    owner, pid, mid = saved_profile(call, sessions)

    def reject(*args):
        raise TargetRejected("Mixed answers")

    monkeypatch.setattr(targets, "resolve_public", reject)
    assert check(sessions, mid, provider_settings).error_type == "auth_unavailable"
    assert call("POST", f"{ROUTE}/{pid}/test", headers=owner).json()["ok"] is False


def test_write_probe_stops_before_login(call, sessions, provider_settings, monkeypatch):
    owner, pid, _ = saved_profile(call, sessions, method="POST")
    monkeypatch.setattr(targets, "resolve_public", lambda *args: pytest.fail("No DNS for write probe"))
    assert call("POST", f"{ROUTE}/{pid}/test", headers=owner).status_code == 422

@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.ConnectError])
def test_identity_provider_messages_are_sanitized(
    call, sessions, provider_settings, monkeypatch, caplog, failure,
):
    owner, pid, mid = saved_profile(call, sessions)

    def unavailable(request):
        assert request.url.path == "/login"
        raise failure(FIXTURE_SECRET)

    mock_http(monkeypatch, unavailable)
    outcome = call("POST", f"{ROUTE}/{pid}/test", headers=owner)
    assert outcome.status_code == 200 and not outcome.json()["ok"]
    assert FIXTURE_SECRET not in outcome.text + caplog.text
    assert check(sessions, mid, provider_settings).error_type == "auth_rejected"


def test_profile_cannot_repurpose_target_as_identity_provider(call, sessions, provider_settings):
    owner = verified(call, sessions)
    provider_settings.approved_auth_urls.append(SCENARIO_URL)
    response = call("POST", ROUTE, headers=owner, json={
        "name": "Bad target", "kind": "dynamic", "url": SCENARIO_URL, "methods": ["GET"],
        "token": dynamic_fields() | {"endpoint": SCENARIO_URL},
    })
    assert response.status_code == 422
    assert FIXTURE_SECRET not in response.text
