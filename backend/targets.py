import asyncio
import socket
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
from ipaddress import IPv6Address, IPv6Network, ip_address
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import urlsplit

import httpx

DNS_WORKERS = 4
TRANSLATION_NETWORKS = (IPv6Network("64:ff9b::/96"), IPv6Network("64:ff9b:1::/48"))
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
    addresses = list(dict.fromkeys(record[4][0] for record in records))
    if not addresses or any(not is_public(address) for address in addresses):
        raise TargetRejected("DNS must resolve exclusively to public addresses.")
    return addresses[0]


@dataclass(frozen=True)
class Observation:
    status_code: int | None
    latency_ms: int
    error_type: str | None


async def read_status(url: httpx.URL, address: str, timeout: float) -> int:
    authority = url.netloc.decode("ascii")
    pinned_host = f"[{address}]" if ":" in address else address
    pinned_url = url.copy_with(host=pinned_host)
    async with asyncio.timeout(timeout):
        async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
            request = client.build_request(
                "GET",
                pinned_url,
                headers={"Host": authority},
                extensions={"sni_hostname": url.raw_host.decode("ascii")},
                timeout=timeout,
            )
            response = await client.send(request, stream=True)
            try:
                return response.status_code
            finally:
                await response.aclose()


def observe(raw_url: str, timeout_ms: int, allowlist: list[str]) -> Observation:
    start = monotonic()
    deadline = start + timeout_ms / 1000
    status = None
    error_type = None
    try:
        url = approved_url(raw_url, allowlist)
        port = url.port or (443 if url.scheme == "https" else 80)
        address = resolve_public(url.raw_host.decode("ascii"), port, deadline - monotonic())
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        status = asyncio.run(read_status(url, address, remaining))
    except TargetRejected:
        error_type = "target_rejected"
    except socket.gaierror:
        error_type = "dns"
    except (FutureTimeout, httpx.TimeoutException):
        error_type = "timeout"
    except httpx.HTTPError:
        error_type = "connection"
    return Observation(status, round((monotonic() - start) * 1000), error_type)
