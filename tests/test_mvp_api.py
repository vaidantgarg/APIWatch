from datetime import timedelta

from sqlalchemy import select

from backend.config import get_settings
from backend.insights import ProviderUnavailable, get_insight_provider
from backend.models import Monitor, User, utc_now
from backend.targets import Observation
from backend.worker import check_monitor
from tests.support import SCENARIO_OPTIONS, SCENARIO_URL

PASSWORD = "validation-only-password"


def register_and_login(call, email="owner@example.com"):
    login = {"email": email, "password": PASSWORD}
    response = call("POST", "/auth/register", json=login | {"name": "Owner"})
    assert response.status_code == 201, response.text
    response = call("POST", "/auth/login", json=login)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def create_monitor(call, headers):
    response = call("POST", "/monitors", headers=headers, json={
        "name": "Status API", "url": SCENARIO_URL, "intervalMinutes": 1,
    })
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_auth_validation_hash_uniqueness_and_rate_limit(call, sessions):
    weak = call("POST", "/auth/register", json={"email": "owner@example.com", "name": "Owner", "password": "abc"})
    assert weak.status_code == 422
    assert "abc" not in weak.text
    headers = register_and_login(call)
    assert call("GET", "/auth/me").status_code == 401
    assert call("GET", "/auth/me", headers=headers).json()["email"] == "owner@example.com"
    duplicate = call("POST", "/auth/register", json={"email": "OWNER@example.com", "name": "Other", "password": PASSWORD})
    assert duplicate.status_code == 409
    with sessions() as db:
        stored = db.scalar(select(User.password_hash))
        assert isinstance(stored, str) and stored.startswith("$argon2id$") and PASSWORD not in stored
    invalid = call("POST", "/auth/login", json={"email": "owner@example.com", "password": "incorrect"})
    assert invalid.status_code == 401
    for _ in range(7):
        assert call("POST", "/auth/login", json={}).status_code == 422
    assert call("POST", "/auth/login", json={}).status_code == 429


def test_monitor_lifecycle_and_ownership(call):
    owner = register_and_login(call)
    other = register_and_login(call, "other@example.com")
    monitor_id = create_monitor(call, owner)
    route = f"/monitors/{monitor_id}"
    view = call("GET", route, headers=owner).json()
    assert view["state"] == "UNKNOWN" and view["timeoutMs"] == 5000
    assert call("GET", "/monitors", headers=other).json() == []
    for verb, path in (("GET", route), ("PATCH", route), ("DELETE", route), ("GET", f"{route}/checks")):
        assert call(verb, path, headers=other, json={}).status_code == 404
    assert call("PATCH", route, headers=owner, json={"url": "https://example.com/other"}).status_code == 422
    assert call("PATCH", route, headers=owner, json={"intervalMinutes": 2}).status_code == 422
    assert call("PATCH", route, headers=owner, json={"timeoutMs": None}).status_code == 422
    assert call("PATCH", route, headers=owner, json={"paused": True}).json()["state"] == "PAUSED"
    assert call("PATCH", route, headers=owner, json={"paused": False}).json()["state"] == "UNKNOWN"
    assert call("DELETE", route, headers=owner).status_code == 204
    assert call("GET", route, headers=owner).json()["archivedAt"]
    assert call("PATCH", route, headers=owner, json={"paused": False}).status_code == 404
    assert call("GET", route, headers=other).status_code == 404
    assert call("GET", "/monitors", headers=owner).json() == []


def test_incident_metrics_notifications_and_provider_failure(call, sessions, test_app):
    owner = register_and_login(call)
    monitor_id = create_monitor(call, owner)
    route = f"/monitors/{monitor_id}"
    empty_metrics = call("GET", f"{route}/metrics", headers=owner).json()
    assert empty_metrics == {
        "authenticationFailures": 0, "completed": 0, "successful": 0, "uptime": None, "failurePercentage": None,
        "averageLatencyMs": None, "minLatencyMs": None, "maxLatencyMs": None,
    }
    now = utc_now()
    samples = [(200, 80), (500, 900), (500, 1000), (500, 1100), (200, 120)]
    for offset, (status, latency) in enumerate(samples):
        with sessions.begin() as db:
            assert check_monitor(
                db, monitor_id, now + timedelta(minutes=offset), SCENARIO_OPTIONS,
                lambda *args: Observation(status, latency, None),
            )
    time_range = {"end": (now + timedelta(minutes=10)).isoformat()}
    metrics = call("GET", f"{route}/metrics", headers=owner, params=time_range).json()
    assert metrics == {
        "authenticationFailures": 0, "completed": 5, "successful": 2, "uptime": 40, "failurePercentage": 60,
        "averageLatencyMs": 100, "minLatencyMs": 80, "maxLatencyMs": 120,
    }
    history = call("GET", f"{route}/checks", headers=owner, params=time_range | {"limit": 2}).json()
    assert history["total"] == 5 and len(history["items"]) == 2
    incidents = call("GET", "/incidents", headers=owner, params=time_range).json()
    assert len(incidents) == 1 and incidents[0]["resolution"] == "RECOVERED"
    notices = call("GET", "/notifications", headers=owner).json()
    assert {(n["eventType"], n["channel"]) for n in notices} == {
        ("OPENED", "IN_APP"), ("OPENED", "EMAIL"), ("RECOVERED", "IN_APP"), ("RECOVERED", "EMAIL"),
    }
    assert len(notices) == 4
    assert call("POST", f"{route}/insights", headers=owner, json={}).status_code == 503
    assert call("GET", "/dashboard", headers=owner).json()["states"]["UP"] == 1

    def provider(payload):
        assert payload["metrics"]["completed"] == 5
        assert not {"url", "email", "token", "name"} & payload.keys()
        return "Repeated HTTP 500 responses. Review service logs as an investigation step."

    test_app.dependency_overrides[get_insight_provider] = lambda: provider
    response = call("POST", f"{route}/insights", headers=owner, json={"incidentId": incidents[0]["id"]})
    assert response.status_code == 200
    assert "HTTP 500" in response.json()["summary"]

    def broken(_payload):
        raise ProviderUnavailable

    test_app.dependency_overrides[get_insight_provider] = lambda: broken
    assert call("POST", f"{route}/insights", headers=owner, json={}).status_code == 503


def open_down_incident(call, sessions):
    owner = register_and_login(call)
    monitor_id = create_monitor(call, owner)
    start = utc_now() - timedelta(minutes=3)
    with sessions.begin() as db:
        db.get(Monitor, monitor_id).next_check_at = start
    for offset in (0, 1):
        with sessions.begin() as db:
            assert check_monitor(
                db, monitor_id, start + timedelta(minutes=offset), SCENARIO_OPTIONS,
                lambda *args: Observation(500, 100, None),
            )
    return owner, monitor_id


def test_archiving_a_down_monitor_closes_without_false_recovery(call, sessions):
    owner, monitor_id = open_down_incident(call, sessions)
    assert call("DELETE", f"/monitors/{monitor_id}", headers=owner).status_code == 204
    assert call("GET", "/incidents", headers=owner).json()[0]["resolution"] == "ARCHIVED"
    assert {notice["eventType"] for notice in call("GET", "/notifications", headers=owner).json()} == {"OPENED"}


def test_target_change_ends_previous_outage_without_recovery(call, sessions, test_app):
    owner, monitor_id = open_down_incident(call, sessions)
    replacement = "https://example.com/second"
    settings = SCENARIO_OPTIONS.model_copy(update={"approved_urls": [SCENARIO_URL, replacement]})
    test_app.dependency_overrides[get_settings] = lambda: settings
    route = f"/monitors/{monitor_id}"
    assert call("PATCH", route, headers=owner, json={"name": "Renamed"}).status_code == 200
    assert call("GET", "/incidents", headers=owner).json()[0]["resolution"] is None
    updated = call("PATCH", route, headers=owner, json={"url": replacement})
    assert updated.status_code == 200
    assert updated.json()["state"] == "UNKNOWN"
    assert call("GET", "/incidents", headers=owner).json()[0]["resolution"] == "TARGET_CHANGED"
    assert {notice["eventType"] for notice in call("GET", "/notifications", headers=owner).json()} == {"OPENED"}


def test_report_rejects_unrepresentable_default_start(call):
    owner = register_and_login(call)
    response = call("GET", "/incidents", headers=owner, params={"end": "0001-01-02T00:00:00Z"})
    assert response.status_code == 422
