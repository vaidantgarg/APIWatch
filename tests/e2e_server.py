"""Loopback-only backend for browser tests and the controlled workshop demo."""

from datetime import timedelta

from fastapi import HTTPException

from backend.auth import CurrentUser
from backend.db import Database
from backend.insights import get_insight_provider
from backend.models import utc_now
from backend.monitors import owned_monitor
from backend.targets import Observation
from backend.worker import check_monitor
from tests.support import SCENARIO_OPTIONS, new_test_database, test_application

engine, sessions = new_test_database()
app = test_application(sessions)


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
    if monitor.paused or monitor.state != "UNKNOWN":
        raise HTTPException(409, "Start with a new, active test monitor.")
    first = utc_now() - timedelta(minutes=4)
    monitor.next_check_at = first
    db.flush()
    for offset, code in enumerate((200, 500, 500, 200)):
        check_monitor(
            db, monitor.id, first + timedelta(minutes=offset), SCENARIO_OPTIONS,
            lambda *args: Observation(code, 80 + offset * 40, None),
        )
    db.commit()
    return {"status": "Controlled scenario completed"}
