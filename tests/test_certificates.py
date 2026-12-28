from datetime import timedelta
from ssl import SSLCertVerificationError

import httpx
import pytest
from sqlalchemy import select

from backend.models import Incident, Monitor, Notification, as_utc, utc_now
from backend.notifications import deliver_next
from backend.targets import Observation, connection_error_type
from backend.worker import check_monitor
from tests.support import SCENARIO_OPTIONS
from tests.test_worker import seed_monitor


def sample(sessions, monitor_id, when, expiry=None, error=None):
    with sessions.begin() as db:
        status = None if error else 200
        return check_monitor(
            db, monitor_id, when, SCENARIO_OPTIONS, lambda *_: Observation(status, 25, error, expiry),
        )


def test_expiry_thresholds_send_once_and_renewal_closes_warning(sessions):
    start = utc_now()
    monitor_id = seed_monitor(sessions, start)
    expires_at = start + timedelta(days=31)
    for day in (0, 1, 2, 24, 25, 30):
        assert sample(sessions, monitor_id, start + timedelta(days=day), expires_at)
    with sessions() as db:
        monitor = db.get(Monitor, monitor_id)
        assert monitor.state == "UP"
        assert as_utc(monitor.tls_expires_at) == expires_at
        assert db.scalars(
            select(Notification.event_type).where(Notification.channel == "IN_APP").order_by(Notification.id)
        ).all() == ["TLS_30D", "TLS_7D", "TLS_1D"]
    sent = []
    with sessions.begin() as db:
        assert deliver_next(db, sent.append, "alerts@example.com", start + timedelta(days=30))
    assert sent[0]["Subject"] == "APIWatch TLS certificate expiry warning"
    assert expires_at.strftime("%Y-%m-%d %H:%M UTC") in sent[0].get_content()

    renewed = start + timedelta(days=120)
    assert sample(sessions, monitor_id, start + timedelta(days=30, minutes=1), renewed)
    assert sample(sessions, monitor_id, start + timedelta(days=30, minutes=2), expires_at)
    with sessions() as db:
        incident = db.scalar(select(Incident))
        assert incident.kind == "TLS_EXPIRY"
        assert incident.closed_at is None
        assert len(db.scalars(select(Notification)).all()) == 6
    assert sample(sessions, monitor_id, start + timedelta(days=30, minutes=3), renewed)
    with sessions() as db:
        assert db.scalar(select(Incident.resolution)) == "CERT_CHANGED"
        assert as_utc(db.get(Monitor, monitor_id).tls_expires_at) == renewed


def test_near_expiry_starts_with_most_urgent_notice_and_tls_failures_affect_availability(sessions):
    start = utc_now()
    monitor_id = seed_monitor(sessions, start)
    assert sample(sessions, monitor_id, start, start + timedelta(hours=3))
    for minute in (1, 2):
        assert sample(sessions, monitor_id, start + timedelta(minutes=minute), error="tls_expired")
    with sessions() as db:
        assert db.get(Monitor, monitor_id).state == "DOWN"
        assert db.scalars(
            select(Notification.event_type).where(Notification.channel == "IN_APP").order_by(Notification.id)
        ).all() == ["TLS_1D", "OPENED"]
        assert db.scalars(select(Incident.kind).order_by(Incident.id)).all() == ["TLS_EXPIRY", "DOWN"]


@pytest.mark.parametrize(("verify_code", "label"), [(10, "tls_expired"), (62, "tls_invalid")])
def test_tls_verification_failure_is_classified_through_httpx(verify_code, label):
    verification_error = SSLCertVerificationError("controlled verification failure")
    verification_error.verify_code = verify_code
    error = httpx.ConnectError("could not connect")
    error.__cause__ = verification_error
    assert connection_error_type(error) == label
