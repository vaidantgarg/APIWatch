import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import func, select

from backend.models import CheckResult, utc_now
from backend.targets import Observation
from backend.worker import check_monitor
from tests.support import SCENARIO_OPTIONS
from tests.test_worker import seed_monitor


@pytest.mark.skipif(not os.environ.get("APIWATCH_TEST_POSTGRES_URL"), reason="requires disposable PostgreSQL")
def test_postgres_worker_skips_locked_monitor(sessions):
    now = utc_now()
    monitor = seed_monitor(sessions, now)
    started = Event()
    finish = Event()

    def observe(*_args):
        started.set()
        assert finish.wait(5)
        return Observation(200, 45, None)

    def first_worker():
        with sessions.begin() as db:
            return check_monitor(db, monitor, now, SCENARIO_OPTIONS, observe)

    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(first_worker)
        try:
            assert started.wait(5)
            with sessions.begin() as db:
                assert not check_monitor(db, monitor, now, SCENARIO_OPTIONS, observe)
        finally:
            finish.set()
        assert first.result(timeout=5)
    with sessions() as db:
        assert db.scalar(select(func.count(CheckResult.id))) == 1
