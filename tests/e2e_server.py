"""Loopback-only backend for browser tests and the controlled workshop demo."""

import base64
import secrets
from pydantic import SecretStr
import atexit
import os
from datetime import timedelta
from email.message import EmailMessage
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException
from sqlalchemy import select

from backend.auth import CurrentUser, account_mailer
from backend.config import Settings
from backend.db import Database
from backend.insights import get_insight_provider
from backend.models import CheckResult, utc_now
from backend.monitors import owned_monitor
from backend.targets import Observation
from backend.worker import check_monitor
from tests.support import SCENARIO_OPTIONS, SCENARIO_URL, new_test_database, test_application

REQUEST_FORM_URL = "https://example.com/request"
demo_directory = TemporaryDirectory(prefix="apiwatch-demo-", ignore_cleanup_errors=True)
engine, sessions = new_test_database(Path(demo_directory.name) / "demo.sqlite3")
browser_origin = os.environ.get("APIWATCH_E2E_MAIL_ORIGIN")
mail_settings = Settings(_env_file=None, public_app_origin=browser_origin)
app = test_application(sessions, SCENARIO_OPTIONS.model_copy(update={
    "profile_key": SecretStr(base64.b64encode(secrets.token_bytes(32)).decode()) if browser_origin else None,
    "approved_auth_urls": ["https://example.com/login"],
    "approved_urls": [SCENARIO_URL, REQUEST_FORM_URL],
    "approved_write_methods": {"https://example.com/login": ["POST"], REQUEST_FORM_URL: ["POST"]},
    "public_app_origin": mail_settings.public_app_origin,
    "smtp_from": "test-mailbox@example.com" if browser_origin else "",
}))

if browser_origin:
    # Keep each controlled browser scenario in its own IP bucket, including reruns.
    @app.middleware("http")
    async def isolate_browser_client(request, call_next):
        scenario = request.headers.get("x-automation-case")
        if scenario and scenario.isdecimal() and len(scenario) <= 6:
            request.scope["client"] = (f"browser-test-{scenario}", 0)
        return await call_next(request)

    reset_links: dict[str, str] = {}

    def capture_mail(message: EmailMessage) -> None:
        for line in message.get_content().splitlines():
            if line.startswith((f"{browser_origin}/reset-password#token=", f"{browser_origin}/verify-email#token=")):
                reset_links[str(message["To"])] = line

    app.dependency_overrides[account_mailer] = lambda: capture_mail

    @app.get("/api/test-mailbox/{email}", include_in_schema=False)
    def read_test_mail(email: str) -> dict[str, str | None]:
        return {"link": reset_links.get(email)}


@atexit.register
def close_demo_database() -> None:
    engine.dispose()
    demo_directory.cleanup()


def test_provider():
    def generate(aggregates: dict) -> str:
        return (
            f"Controlled demo summary: {aggregates['metrics']['completed']} checks were recorded. "
            "Review service logs to investigate the simulated failure."
        )

    return generate


app.dependency_overrides[get_insight_provider] = test_provider


@app.post("/api/test-scenario/{monitor_id}", include_in_schema=False)
def run_test_scenario(monitor_id: int, user: CurrentUser, db: Database) -> dict[str, str]:
    monitor = owned_monitor(db, user.id, monitor_id, lock=True)
    if monitor.method != "GET" or monitor.url != SCENARIO_URL:
        raise HTTPException(422, "Use the GET workshop endpoint for this scenario.")
    existing_check = db.scalar(select(CheckResult.id).where(CheckResult.monitor_id == monitor_id).limit(1))
    if monitor.paused or monitor.state != "UNKNOWN" or existing_check is not None:
        raise HTTPException(409, "Start with a new, active test monitor.")
    if monitor.expected_status != 200:
        raise HTTPException(422, "Set the expected HTTP status to 200 for this demo.")
    interval = timedelta(minutes=monitor.interval_minutes)
    first = utc_now() - 4 * interval
    monitor.next_check_at = first
    db.flush()
    for offset, code in enumerate((200, 500, 500, 200)):
        check_monitor(
            db, monitor.id, first + offset * interval, SCENARIO_OPTIONS,
            lambda *args: Observation(code, 80 + offset * 40, None, first + timedelta(days=20)),
        )
    db.commit()
    return {"status": "Controlled scenario completed"}
