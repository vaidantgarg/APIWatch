import asyncio
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import UTC, datetime
from ipaddress import IPv4Address, IPv6Address, IPv6Network, ip_address
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import urlsplit

import httpx

from backend.config import StaticCredential, Settings
from backend.request_config import (
    MAX_ASSERTION_BODY,
    RequestConfig,
    RequestPolicyError,
    assertions_pass,
    authorize_request,
    encode_json,
)

DNS_WORKERS = 4
NAT64_WELL_KNOWN_PREFIX = IPv6Network("64:ff9b::/96")
TRANSLATION_NETWORKS = (NAT64_WELL_KNOWN_PREFIX, IPv6Network("64:ff9b:1::/48"))
OPENSSL_CERT_HAS_EXPIRED = 10
resolver_pool = ThreadPoolExecutor(max_workers=DNS_WORKERS, thread_name_prefix="apiwatch-dns")
resolver_slots = BoundedSemaphore(DNS_WORKERS)


class TargetRejected(ValueError):
    pass


def normalize_url(raw: str) -> httpx.URL:
    try:
        parsed = urlsplit(raw)
        url = httpx.URL(raw)
        port = parsed.port
    except (ValueError, httpx.InvalidURL) as error:
        raise TargetRejected("Enter a valid public HTTP or HTTPS URL.") from error
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or not url.host
        or parsed.username is not None
        or parsed.password is not None
        or "?" in raw
        or "#" in raw
        or "\\" in raw
        or "%" in parsed.netloc
        or any(character.isspace() or ord(character) < 32 for character in raw)
        or (port is not None and port != {"http": 80, "https": 443}[parsed.scheme])
    ):
        raise TargetRejected("Use a public HTTP(S) URL on its default port without credentials, query, or fragment.")
    hostname = url.host.rstrip(".").casefold()
    if hostname == "localhost" or hostname.endswith((".localhost", ".local")):
        raise TargetRejected("Use a public hostname or address.")
    try:
        public = is_public(hostname)
    except ValueError:
        pass
    else:
        if not public:
            raise TargetRejected("Use a public hostname or address.")
    return url


def approved_url(raw: str, allowlist: list[str]) -> httpx.URL:
    url = normalize_url(raw)
    if url not in {normalize_url(approved) for approved in allowlist}:
        raise TargetRejected("This exact URL is not on the approved endpoint list.")
    return url


def is_public(raw_address: str) -> bool:
    address = ip_address(raw_address)
    if isinstance(address, IPv6Address):
        if address.ipv4_mapped is not None:
            return is_public(str(address.ipv4_mapped))
        if address.sixtofour is not None or address.teredo is not None or any(
            address in network for network in TRANSLATION_NETWORKS
        ):
            return False
    return address.is_global and not address.is_multicast and not address.is_reserved


def resolve_public(host: str, port: int, timeout: float) -> str:
    if not resolver_slots.acquire(blocking=False):
        raise TimeoutError("DNS capacity is busy")
    query = resolver_pool.submit(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
    query.add_done_callback(lambda _: resolver_slots.release())
    records = query.result(timeout=timeout)
    addresses = dict.fromkeys(ip_address(record[4][0]) for record in records)
    # Discard a DNS64 duplicate only when its native IPv4 answer was also returned.
    candidates = [
        address
        for address in addresses
        if not (
            isinstance(address, IPv6Address)
            and address.scope_id is None
            and address in NAT64_WELL_KNOWN_PREFIX
            and IPv4Address(address.packed[-4:]) in addresses
        )
    ]
    if not candidates or any(not is_public(str(address)) for address in candidates):
        raise TargetRejected("DNS must resolve exclusively to public addresses.")
    return str(candidates[0])


@dataclass(frozen=True)
class Observation:
    status_code: int | None
    latency_ms: int
    error_type: str | None
    tls_expires_at: datetime | None = None


def certificate_expiry(response: httpx.Response) -> datetime | None:
    stream = response.extensions.get("network_stream")
    tls = stream.get_extra_info("ssl_object") if stream is not None else None
    certificate = tls.getpeercert() if tls is not None else None
    expires_at = certificate.get("notAfter") if certificate else None
    if expires_at:
        return datetime.fromtimestamp(ssl.cert_time_to_seconds(expires_at), UTC)
    return None


def connection_error_type(error: BaseException) -> str:
    cause: BaseException | None = error
    while cause is not None:
        if isinstance(cause, ssl.SSLCertVerificationError):
            return "tls_expired" if cause.verify_code == OPENSSL_CERT_HAS_EXPIRED else "tls_invalid"
        cause = cause.__cause__ or cause.__context__
    return "connection"


def pin_target(url: httpx.URL, address: str) -> tuple[str, httpx.URL]:
    authority = url.netloc.decode("ascii")
    pinned_host = f"[{address}]" if ":" in address else address
    pinned_url = url.copy_with(host=pinned_host)
    return authority, pinned_url


async def read_response(
    url: httpx.URL,
    address: str,
    timeout: float,
    *,
    method: str,
    config: RequestConfig,
    auth_headers: dict[str, str],
    auth: httpx.Auth | None,
    expected_status: int,
) -> tuple[int | None, str | None, datetime | None]:
    authority, pinned_url = pin_target(url, address)
    headers = httpx.Headers([(header.name, header.value) for header in config.headers])
    headers.update(auth_headers)
    headers.update({"Host": authority, "Accept-Encoding": "identity"})
    body = None
    if config.json_body is not None:
        body = encode_json(config.json_body)
        headers["Content-Type"] = "application/json"
    status = None
    expires_at = None
    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
                request = client.build_request(
                    method,
                    pinned_url,
                    headers=headers,
                    params=[(param.name, param.value) for param in config.params],
                    content=body,
                    extensions={"sni_hostname": url.raw_host.decode("ascii")},
                    timeout=timeout,
                )
                response = await client.send(request, stream=True, auth=auth)
                try:
                    status = response.status_code
                    if url.scheme == "https":
                        expires_at = certificate_expiry(response)
                    if status != expected_status or not config.assertions:
                        return status, None, expires_at
                    return status, await check_response_body(response, config), expires_at
                finally:
                    await response.aclose()
    except (TimeoutError, httpx.TimeoutException):
        return status, "timeout", expires_at
    except httpx.LocalProtocolError:
        return status, "request_configuration", expires_at
    except httpx.HTTPError as error:
        return status, connection_error_type(error), expires_at


async def check_response_body(response: httpx.Response, config: RequestConfig) -> str | None:
    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
        return "unsupported_response_encoding"
    chunks = bytearray()
    async for chunk in response.aiter_raw():
        if len(chunks) + len(chunk) > MAX_ASSERTION_BODY:
            return "response_too_large"
        chunks.extend(chunk)
    try:
        text = chunks.decode(response.encoding or "utf-8")
    except (UnicodeError, LookupError):
        return "response_assertion_failed"
    return None if assertions_pass(config.assertions, text) else "response_assertion_failed"


def observe(
    raw_url: str, timeout_ms: int, allowlist: list[str], *,
    method: str = "GET", request_config: RequestConfig | None = None, expected_status: int = 200,
    settings: Settings | None = None, credential: StaticCredential | None = None,
) -> Observation:
    start = monotonic()
    deadline = start + timeout_ms / 1000
    status = None
    error_type = None
    expires_at = None
    try:
        url = approved_url(raw_url, allowlist)
        config = request_config or RequestConfig()
        if settings is None:
            config.validate_method(method)
            if method not in {"GET", "HEAD"} or config.authorization.kind != "none":
                raise RequestPolicyError("Configured requests require server authorization.")
            auth_headers, auth = {}, None
        else:
            auth_headers, auth = authorize_request(url, method, config, settings, credential)
        port = url.port or (443 if url.scheme == "https" else 80)
        address = resolve_public(url.raw_host.decode("ascii"), port, deadline - monotonic())
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        status, error_type, expires_at = asyncio.run(read_response(
            url, address, remaining, method=method, config=config,
            auth_headers=auth_headers, auth=auth, expected_status=expected_status,
        ))
    except TargetRejected:
        error_type = "target_rejected"
    except (RequestPolicyError, httpx.LocalProtocolError, UnicodeError):
        error_type = "request_configuration"
    except socket.gaierror:
        error_type = "dns"
    except (FutureTimeout, httpx.TimeoutException):
        error_type = "timeout"
    except httpx.HTTPError:
        error_type = "connection"
    return Observation(status, round((monotonic() - start) * 1000), error_type, expires_at)
