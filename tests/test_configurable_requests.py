import base64
import json
from secrets import token_bytes
from datetime import timedelta

import httpx
import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import DateTime, bindparam, select, text

from backend import targets
from backend.config import MonitorCredential, get_settings
from backend.models import User, CheckResult, Incident, Monitor, utc_now
from backend.profile_service import ProfileInput, new_profile
from backend.request_config import MAX_ASSERTION_BODY, RequestConfig
from backend.targets import Observation, observe
from backend.worker import check_monitor
from tests.support import SCENARIO_OPTIONS, SCENARIO_URL, new_test_database
from tests.test_mvp_api import create_monitor, register_and_login

OWNER = "owner@example.com"
FIXTURE_SECRET = "fixture-secret-for-http"


def settings_with_credential(kind="bearer", **fields):
    credential = MonitorCredential(
        **({"owner_email": OWNER, "url": SCENARIO_URL, "kind": kind, "secret": FIXTURE_SECRET} | fields),
    )
    return SCENARIO_OPTIONS.model_copy(update={
        "approved_write_methods": {SCENARIO_URL: ["POST"]},
        "profile_key": SecretStr(base64.b64encode(token_bytes(32)).decode()),
        "monitor_credentials": {"workshop": credential},
    })


def mock_http(monkeypatch, handler):
    client = httpx.AsyncClient
    monkeypatch.setattr(targets, "resolve_public", lambda *args: "8.8.8.8")
    monkeypatch.setattr(targets.httpx, "AsyncClient", lambda **kwargs: client(
        transport=kwargs.pop("transport", httpx.MockTransport(handler)), **kwargs,
    ))


def streamed_response(status, body=b"", **kwargs):
    return httpx.Response(status, stream=httpx.ByteStream(body), **kwargs)


def test_saved_post_uses_query_headers_json_auth_and_assertions(monkeypatch, call, sessions, test_app):
    settings = settings_with_credential()
    test_app.dependency_overrides[get_settings] = lambda: settings
    owner = register_and_login(call)
    with sessions.begin() as db:
        account = db.scalar(select(User).where(User.email == OWNER))
        account.email_verified_at = utc_now()
        profile = new_profile(account, ProfileInput(
            name="workshop", url=SCENARIO_URL, methods=["POST"], kind="bearer", secret=FIXTURE_SECRET,
        ), settings)
        db.add(profile)
        reference = profile.id
    model = {
        "name": "Synthetic POST",
        "url": SCENARIO_URL,
        "method": "POST",
        "intervalMinutes": 1,
        "expectedStatus": 201,
        "requestConfig": {
            "params": [{"name": "tag", "value": "first"}, {"name": "tag", "value": "second"}],
            "headers": [{"name": "X-Flavor", "value": "sample"}],
            "authorization": {"kind": "bearer", "credentialRef": reference},
            "jsonBody": {"case": "sample", "count": 2},
            "assertions": [
                {"kind": "json_equals", "path": "result.items.0.ok", "value": True},
                {"kind": "json_exists", "path": "result.detail"},
                {"kind": "contains_text", "value": "detail"},
            ],
        },
    }
    saved = call("POST", "/monitors", headers=owner, json=model)
    assert saved.status_code == 201
    assert saved.json()["method"] == "POST"
    assert FIXTURE_SECRET not in saved.text
    assert saved.json()["requestConfig"]["authorization"]["credentialRef"] == reference
    monitor_id = saved.json()["id"]
    edited = call("PATCH", f"/monitors/{monitor_id}", headers=owner, json={"name": "Edited"})
    assert edited.status_code == 200 and edited.json()["requestConfig"] == saved.json()["requestConfig"]

    def responder(request):
        assert request.method == "POST"
        assert request.url.host == "8.8.8.8"
        assert request.headers["Host"] == "example.com"
        assert request.url.params.get_list("tag") == ["first", "second"]
        assert request.headers["X-Flavor"] == "sample"
        assert request.headers["Authorization"] == f"Bearer {FIXTURE_SECRET}"
        assert request.headers["Content-Type"] == "application/json"
        assert json.loads(request.content) == {"case": "sample", "count": 2}
        return streamed_response(201, b'{"result":{"items":[{"ok":true}],"detail":null},"private":"discarded"}')

    with monkeypatch.context() as transport:
        mock_http(transport, responder)
        with sessions.begin() as db:
            assert check_monitor(db, monitor_id, utc_now(), settings)

    with sessions() as db:
        result = db.scalar(select(CheckResult))
        assert result.success and result.status_code == 201 and result.error_type is None
        assert FIXTURE_SECRET not in json.dumps(db.get(Monitor, monitor_id).request_config)
    history = call("GET", f"/monitors/{monitor_id}/checks", headers=owner)
    assert history.status_code == 200
    assert "discarded" not in history.text and FIXTURE_SECRET not in history.text


@pytest.mark.parametrize("kind", ["api_key", "basic"])
def test_api_key_and_basic_use_server_credentials(monkeypatch, kind):
    settings = settings_with_credential(kind, username="fixture-user", header_name="X-Lab-Key")
    config = RequestConfig.model_validate({"authorization": {"kind": kind, "credentialRef": "workshop"}})

    def responder(request):
        if kind == "api_key":
            assert request.headers["X-Lab-Key"] == FIXTURE_SECRET
        else:
            encoded = base64.b64encode(f"fixture-user:{FIXTURE_SECRET}".encode()).decode()
            assert request.headers["Authorization"] == f"Basic {encoded}"
        return streamed_response(200)

    mock_http(monkeypatch, responder)
    result = observe(SCENARIO_URL, 1000, settings.approved_urls, settings=settings, credential=settings.monitor_credentials["workshop"], request_config=config)
    assert result.status_code == 200 and result.error_type is None


@pytest.mark.parametrize(("patch", "message"), [
    ({"method": "DELETE"}, None),
    ({"method": "PUT"}, "explicit approval"),
    ({"method": "HEAD", "requestConfig": {"assertions": [{"kind": "contains_text", "value": "ok"}]}}, "Body assertions"),
    ({"requestConfig": {"jsonBody": {"sample": True}}}, "JSON body"),
    ({"requestConfig": {"authorization": {"kind": "bearer"}}}, "reference"),
    ({"requestConfig": {"authorization": {"kind": "bearer", "credentialRef": "unknown"}}}, "unavailable"),
    ({"requestConfig": {"params": [{"name": "access_token", "value": "suppressed"}]}}, "non-sensitive"),
    ({"requestConfig": {"headers": [{"name": "Authorization", "value": "suppressed"}]}}, "non-sensitive"),
    ({"requestConfig": {"headers": [{"name": "Host", "value": "other.example.com"}]}}, "transport"),
    ({"requestConfig": {"headers": [{"name": "X-Lab", "value": FIXTURE_SECRET}]}}, "server-managed secret"),
    ({"method": "POST", "requestConfig": {"jsonBody": {"password": "suppressed"}}}, "non-sensitive JSON"),
    ({"url": "https://example.com/other"}, "approved endpoint list"),
])
def test_monitor_validation_and_redaction(call, test_app, patch, message):
    test_app.dependency_overrides[get_settings] = lambda: settings_with_credential()
    owner = register_and_login(call)
    result = call("POST", "/monitors", headers=owner, json={
        "name": "Invalid", "url": SCENARIO_URL, "intervalMinutes": 1,
    } | patch)
    assert result.status_code == 422
    if message:
        assert message in result.text
    assert "suppressed" not in result.text and FIXTURE_SECRET not in result.text


def test_invalid_json_and_cross_account_reference(call, test_app, sessions):
    test_app.dependency_overrides[get_settings] = lambda: settings_with_credential()
    owner = register_and_login(call)
    malformed = call("POST", "/monitors", headers=owner | {"Content-Type": "application/json"},
                     content='{"requestConfig":{"jsonBody":')
    assert malformed.status_code == 422
    with sessions.begin() as db:
        account = db.scalar(select(User).where(User.email == OWNER))
        account.email_verified_at = utc_now()
        profile = new_profile(account, ProfileInput(
            name="workshop", url=SCENARIO_URL, methods=["GET"], kind="bearer", secret=FIXTURE_SECRET,
        ), settings_with_credential())
        db.add(profile)
        reference = profile.id
    other = register_and_login(call, "other@example.com")
    result = call("POST", "/monitors", headers=other, json={
        "name": "Other", "url": SCENARIO_URL, "intervalMinutes": 1,
        "requestConfig": {"authorization": {"kind": "bearer", "credentialRef": reference}},
    })
    assert result.status_code == 422 and "unavailable" in result.text


@pytest.mark.parametrize(("body", "status", "expected_error"), [
    (b'{"ok":false}', 200, "response_assertion_failed"),
    (b'{"ok":1}', 200, "response_assertion_failed"),
    (b'invalid json', 200, "response_assertion_failed"),
    (b'x' * (MAX_ASSERTION_BODY + 1), 200, "response_too_large"),
    (b'no matching assertion needed', 500, None),
])
def test_response_assertions_preserve_status(monkeypatch, body, status, expected_error):
    mock_http(monkeypatch, lambda _: streamed_response(status, body))
    config = RequestConfig.model_validate({"assertions": [{"kind": "json_equals", "path": "ok", "value": True}]})
    result = observe(SCENARIO_URL, 1000, [SCENARIO_URL], request_config=config)
    assert result.status_code == status and result.error_type == expected_error


def test_head_and_timeout(monkeypatch):
    def responder(request):
        assert request.method == "HEAD" and not request.content
        raise httpx.ReadTimeout("controlled")

    mock_http(monkeypatch, responder)
    result = observe(SCENARIO_URL, 1000, [SCENARIO_URL], method="HEAD")
    assert result.status_code is None and result.error_type == "timeout" and result.latency_ms >= 0


def test_body_timeout_preserves_received_http_status(monkeypatch):
    class DelayedBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'{"ok":'
            raise httpx.ReadTimeout("controlled body timeout")

    mock_http(monkeypatch, lambda _: httpx.Response(200, stream=DelayedBody()))
    config = RequestConfig.model_validate({"assertions": [{"kind": "json_exists", "path": "ok"}]})
    result = observe(SCENARIO_URL, 1000, [SCENARIO_URL], request_config=config)
    assert result.status_code == 200 and result.error_type == "timeout"


def test_policy_rechecks_before_any_connection(monkeypatch):
    monkeypatch.setattr(targets, "resolve_public", lambda *args: pytest.fail("Request policy must stop before DNS."))
    denied = observe(SCENARIO_URL, 1000, [SCENARIO_URL], method="POST", settings=SCENARIO_OPTIONS)
    rejected = observe(SCENARIO_URL, 1000, [], method="POST", settings=settings_with_credential())
    assert denied.error_type == "request_configuration"
    assert rejected.error_type == "target_rejected"


def test_setup_and_assertion_failures_do_not_open_or_close_a_down_incident(call, sessions):
    headers = register_and_login(call)
    monitor_id = create_monitor(call, headers)
    now = utc_now()
    sequence = [
        Observation(401, 30, None),
        Observation(None, 0, "request_configuration"),
        Observation(200, 30, "response_assertion_failed"),
        Observation(None, 5, "target_rejected"),
        Observation(500, 30, None),
        Observation(500, 30, None),
        Observation(403, 30, None),
        Observation(200, 30, None),
    ]
    for index, sample in enumerate(sequence):
        with sessions.begin() as db:
            check_monitor(db, monitor_id, now + timedelta(minutes=index), SCENARIO_OPTIONS, lambda *args: sample)
            if index == 3:
                assert db.scalar(select(Incident.id)) is None
            if index == 6:
                assert db.scalar(select(Incident)).closed_at is None
    with sessions() as db:
        assert db.scalar(select(Incident)).resolution == "RECOVERED"
        assert [row.error_type for row in db.scalars(select(CheckResult).order_by(CheckResult.id))] == [
            "authentication_failed", "request_configuration", "response_assertion_failed", "target_rejected",
            "unexpected_status", "unexpected_status", "authentication_failed", None,
        ]


def test_migration_preserves_legacy_monitor_and_check():
    engine, sessions = new_test_database(revision="0001")
    try:
        now = utc_now()
        now_type = bindparam("now", type_=DateTime(timezone=True))
        with engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO users (id, name, email, password_hash, created_at) "
                "VALUES (1, 'Owner', 'owner@example.com', 'fixture hash', :now)"
            ).bindparams(now_type), {"now": now})
            connection.execute(text(
                "INSERT INTO monitors (id, user_id, name, url, interval_minutes, expected_status, timeout_ms, "
                "latency_threshold_ms, state, paused, next_check_at, failure_streak, slow_streak) "
                "VALUES (1, 1, 'Legacy', :url, 1, 200, 5000, 1000, 'UP', false, :now, 0, 0)"
            ).bindparams(now_type), {"url": SCENARIO_URL, "now": now})
            connection.execute(text(
                "INSERT INTO check_results (id, monitor_id, scheduled_at, checked_at, status_code, latency_ms, success) "
                "VALUES (1, 1, :now, :now, 200, 80, true)"
            ).bindparams(now_type), {"now": now})
        with engine.begin() as connection:
            config = Config("alembic.ini")
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        with sessions() as db:
            monitor = db.get(Monitor, 1)
            assert (monitor.name, monitor.url, monitor.method, monitor.request_config, monitor.state) == (
                "Legacy", SCENARIO_URL, "GET", {}, "UP",
            )
            assert db.get(CheckResult, 1).status_code == 200
    finally:
        engine.dispose()


def test_partial_edit_revalidates_existing_assertions(call):
    owner = register_and_login(call)
    monitor_id = create_monitor(call, owner)
    route = f"/monitors/{monitor_id}"
    config = {"assertions": [{"kind": "json_exists", "path": "status"}]}
    assert call("PATCH", route, headers=owner, json={"requestConfig": config}).status_code == 200
    assert call("PATCH", route, headers=owner, json={"method": "HEAD"}).status_code == 422
    assert call("GET", route, headers=owner).json()["method"] == "GET"
