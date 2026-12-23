from datetime import timedelta

import pytest
from sqlalchemy import func, select

from backend.models import CheckResult, Incident, MissedChecks, Monitor, Notification, User, utc_now
from backend.notifications import deliver_next
from backend.targets import Observation
from backend.worker import check_monitor
from tests.support import SCENARIO_OPTIONS, SCENARIO_URL


def seed_monitor(sessions, now):
    with sessions.begin() as db:
        user = User(name="Owner", email="owner@example.com", password_hash="unused fixture value")
        db.add(user)
        db.flush()
        monitor = Monitor(
            user_id=user.id, name="Demo", url=SCENARIO_URL, interval_minutes=1,
            expected_status=200, timeout_ms=5000, latency_threshold_ms=1000, next_check_at=now,
        )
        db.add(monitor)
        db.flush()
        return monitor.id


def sample(sessions, monitor_id, now, status=200, latency=100, error=None):
    with sessions.begin() as db:
        return check_monitor(
            db, monitor_id, now, SCENARIO_OPTIONS, lambda *args: Observation(status, latency, error),
        )


def test_missed_checks_duplicates_pause_and_rollback(sessions):
    start = utc_now()
    monitor = seed_monitor(sessions, start)
    now = start + timedelta(minutes=3)
    assert sample(sessions, monitor, now)
    assert not sample(sessions, monitor, now)

    def unavailable(*args):
        raise RuntimeError("controlled worker failure")

    with pytest.raises(RuntimeError), sessions.begin() as db:
        check_monitor(db, monitor, now + timedelta(minutes=1), SCENARIO_OPTIONS, unavailable)
    assert sample(sessions, monitor, now + timedelta(minutes=1))
    with sessions.begin() as db:
        assert db.scalar(select(MissedChecks.count)) == 3
        assert db.scalar(select(func.count(CheckResult.id))) == 2
        db.get(Monitor, monitor).paused = True
    assert not sample(sessions, monitor, now + timedelta(minutes=2))


def test_latency_threshold_recovery_and_down_supersession(sessions):
    start = utc_now()
    monitor = seed_monitor(sessions, start)
    inputs = [(200, 1001)] * 3 + [(200, 1000)] + [(200, 1200)] * 3 + [(500, 20)] * 2 + [(200, 20)]
    states = ["UP", "UP", "DEGRADED", "UP", "UP", "UP", "DEGRADED", "DEGRADED", "DOWN", "UP"]
    for offset, ((code, latency), state) in enumerate(zip(inputs, states, strict=True)):
        assert sample(sessions, monitor, start + timedelta(minutes=offset), code, latency)
        with sessions() as db:
            assert db.get(Monitor, monitor).state == state
    with sessions() as db:
        incidents = db.scalars(select(Incident).order_by(Incident.id)).all()
        assert [(row.kind, row.resolution) for row in incidents] == [
            ("DEGRADED", "RECOVERED"), ("DEGRADED", "SUPERSEDED"), ("DOWN", "RECOVERED"),
        ]
        assert db.scalar(select(func.count(Notification.id))) == 10


def test_email_queue_retry_limit_and_delivery(sessions):
    start = utc_now()
    monitor = seed_monitor(sessions, start)
    assert sample(sessions, monitor, start, 500)
    assert sample(sessions, monitor, start + timedelta(minutes=1), 500)
    assert sample(sessions, monitor, start + timedelta(minutes=2))
    sent = []

    def failed(message):
        sent.append(message)
        raise OSError("controlled network failure")

    with sessions.begin() as db:
        assert deliver_next(db, sent.append, "alerts@example.com", start + timedelta(minutes=2))
    for offset in (2, 4, 6, 8):
        with sessions.begin() as db:
            assert deliver_next(db, failed, "alerts@example.com", start + timedelta(minutes=offset))
    with sessions.begin() as db:
        assert not deliver_next(db, failed, "alerts@example.com", start + timedelta(minutes=10))
        notices = db.scalars(select(Notification).where(Notification.channel == "EMAIL").order_by(Notification.id)).all()
        assert [(notice.delivery_status, notice.attempts) for notice in notices] == [("DELIVERED", 1), ("FAILED", 4)]
    assert len(sent) == 5
    assert sent[0]["From"] == "alerts@example.com"
    assert sent[0]["To"] == "owner@example.com"
    assert sent[0]["Subject"] == "APIWatch down incident opened"
    assert "was opened." in sent[0].get_content()
    assert sent[0]["Message-ID"] != sent[1]["Message-ID"]
    assert all(message["Subject"] == "APIWatch down incident recovered" for message in sent[1:])
    assert len({message["Message-ID"] for message in sent[1:]}) == 1
