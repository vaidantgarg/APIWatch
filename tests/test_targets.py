import asyncio
from datetime import UTC, datetime
from unittest.mock import Mock
import socket

import httpx
import pytest

from backend import targets


@pytest.mark.parametrize("url", [
    "file:///var/data", "http://localhost/health", "http://127.0.0.1/health",
    "http://169.254.169.254/health", "http://[::ffff:127.0.0.1]/health",
    "https://example.com:8443/health", "https://demo@example.com/health",
    "https://example.com/health?private=value", "https://example.com/health#other",
])
def test_reject_unsafe_urls(url):
    with pytest.raises(targets.TargetRejected):
        targets.normalize_url(url)


def test_dns_requires_all_addresses_public(monkeypatch):
    answers = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.1", 443)),
    ]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: answers)
    with pytest.raises(targets.TargetRejected):
        targets.resolve_public("example.com", 443, 1)
    answers.pop()
    assert targets.resolve_public("example.com", 443, 1) == "8.8.8.8"


@pytest.mark.parametrize(("ipv4_answers", "expected"), [
    (["8.8.8.8"], "8.8.8.8"),
    ([], None),
    (["1.1.1.1"], None),
    (["8.8.8.8", "192.168.1.1"], None),
])
def test_dns64_discards_only_a_duplicate_native_answer(monkeypatch, ipv4_answers, expected):
    answers = [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("64:ff9b::808:808", 443, 0, 0))]
    answers.extend((socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ipv4_answers)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: answers)

    if expected is None:
        with pytest.raises(targets.TargetRejected):
            targets.resolve_public("example.com", 443, 1)
    else:
        assert targets.resolve_public("example.com", 443, 1) == expected


def test_request_pins_address_keeps_tls_host_and_does_not_follow_redirect(monkeypatch):
    requests = []

    def responder(request):
        requests.append(request)
        stream = Mock()
        stream.get_extra_info.return_value.getpeercert.return_value = {"notAfter": "Feb  1 00:00:00 2030 GMT"}
        return httpx.Response(
            302, headers={"Location": "https://another.example.com/"},
            extensions={"network_stream": stream},
        )

    original = httpx.AsyncClient

    def mock_client(**kwargs):
        assert kwargs == {"follow_redirects": False, "trust_env": False}
        return original(transport=httpx.MockTransport(responder), **kwargs)

    monkeypatch.setattr(targets.httpx, "AsyncClient", mock_client)
    result = asyncio.run(targets.read_response(
        httpx.URL("https://example.com/health"), "2606:4700::1111", 1,
        method="GET", config=targets.RequestConfig(), auth_headers={}, auth=None, expected_status=200,
    ))
    assert result == (302, None, datetime(2030, 2, 1, tzinfo=UTC)) and len(requests) == 1
    assert requests[0].url.host == "2606:4700::1111"
    assert requests[0].headers["Host"] == "example.com"
    assert requests[0].extensions["sni_hostname"] == "example.com"
