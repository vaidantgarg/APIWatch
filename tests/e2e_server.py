"""Loopback-only backend for browser tests and the controlled workshop demo."""

import atexit
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException
from sqlalchemy import select

from backend.auth import CurrentUser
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
app = test_application(sessions, SCENARIO_OPTIONS.model_copy(update={
    "approved_urls": [SCENARIO_URL, REQUEST_FORM_URL],
    "approved_write_methods": {REQUEST_FORM_URL: ["POST"]},
}))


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
