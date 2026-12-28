"""One bounded HTTPS exchange. Never pass provider bodies or exceptions to clients."""
import asyncio
import json
import re
from dataclasses import dataclass, field
from time import monotonic
from typing import Literal
from urllib.parse import quote_plus, urlencode

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from backend import targets
from backend.config import Settings
from backend.request_config import (
    HEADER_NAME, RESERVED_HEADERS, RequestPolicyError, check_header_value, encode_json, normalized_name,
)

MAX_TOKEN_RESPONSE = 32 * 1024
MAX_LIFETIME = 86_400
TOKEN_KINDS = {"dynamic", "oauth2"}
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9._~+/-]+=*")
PROTECTED_HEADERS = RESERVED_HEADERS | {"cookie", "setcookie", "contenttype", "accept"}
PATH_PATTERN = r"^[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+){0,7}$"


class AuthenticationFailure(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class TokenInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    endpoint: str = Field(max_length=2048)
    method: Literal["GET", "POST", "PUT", "PATCH"] = "POST"
    headers: SecretStr = Field(default=SecretStr("{}"), max_length=8192)
    payload: SecretStr = Field(default=SecretStr("{}"), max_length=16384)
    token_path: str = Field(default="access_token", pattern=PATH_PATTERN, max_length=160)
    expiry_path: str | None = Field(default=None, pattern=PATH_PATTERN, max_length=160)
    lifetime: int | None = Field(default=None, ge=1, le=MAX_LIFETIME, strict=True)
    client_id: SecretStr | None = Field(default=None, max_length=512)
    client_secret: SecretStr | None = Field(default=None, max_length=2048)
    scope: SecretStr | None = Field(default=None, max_length=1024)

    def encryption_input(self) -> dict:
        return {
            name: value.get_secret_value() if isinstance(value, SecretStr) else value
            for name, value in self.__dict__.items()
        }


@dataclass(repr=False)
class TokenRequest:
    endpoint: httpx.URL
    method: str
    headers: dict[str, str]
    body: bytes | None
    auth: httpx.Auth | None


@dataclass(frozen=True)
class AccessGrant:
    value: str = field(repr=False)
    lifetime: int


def object_fields(value: SecretStr) -> dict:
    try:
        parsed = json.loads(value.get_secret_value())
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, RecursionError, UnicodeError):
        pass
    raise RequestPolicyError("Authentication headers and payload must be valid JSON objects.")


def oauth_request(config: TokenInput, destination: httpx.URL) -> TokenRequest:
    if (
        config.method != "POST" or not config.client_id or not config.client_secret
        or config.token_path != "access_token" or config.expiry_path
    ):
        raise RequestPolicyError("Client Credentials requires POST, a client ID and a client secret.")
    client_id = config.client_id.get_secret_value()
    secret = config.client_secret.get_secret_value()
    if not client_id or not secret:
        raise RequestPolicyError("Provide both OAuth client fields.")
    form = {"grant_type": "client_credentials"}
    if config.scope:
        form["scope"] = config.scope.get_secret_value()
    return TokenRequest(
        destination, "POST", {"Content-Type": "application/x-www-form-urlencoded"},
        urlencode(form).encode("ascii"), httpx.BasicAuth(quote_plus(client_id), quote_plus(secret)),
    )


def token_request(config: TokenInput, kind: str, settings: Settings) -> TokenRequest:
    destination = targets.approved_url(config.endpoint, settings.approved_auth_urls)
    if destination.scheme != "https":
        raise RequestPolicyError("The authentication endpoint requires approved HTTPS.")
    if str(destination) in {str(targets.normalize_url(url)) for url in settings.approved_urls}:
        raise RequestPolicyError("Use a dedicated login endpoint outside the monitored destination list.")
    if config.method != "GET" and config.method not in settings.approved_write_methods.get(str(destination), ()):
        raise RequestPolicyError("Approve this exact authentication endpoint and method before use.")

    custom = object_fields(config.headers)
    payload = object_fields(config.payload)
    if kind == "oauth2":
        if payload or custom:
            raise RequestPolicyError("Use the dedicated OAuth fields for Client Credentials.")
        return oauth_request(config, destination)
    if config.client_id or config.client_secret or config.scope:
        raise RequestPolicyError("Client credentials require OAuth.")
    if not custom and not payload:
        raise RequestPolicyError("Supply private login headers or a login payload.")
    if config.method == "GET" and payload:
        raise RequestPolicyError("GET authentication uses headers only.")
    if not config.expiry_path and not config.lifetime:
        raise RequestPolicyError("Set an expiry field or a conservative lifetime in seconds.")
    if len(custom) > 20 or len(config.headers.get_secret_value().encode()) > 8192:
        raise RequestPolicyError("Too many authentication headers.")
    headers = {}
    for name, value in custom.items():
        if (
            not HEADER_NAME.fullmatch(name) or normalized_name(name) in PROTECTED_HEADERS or not normalized_name(name)
            or name.lower().startswith("proxy") or name.lower() in headers
            or not isinstance(value, str) or not check_header_value(value) or value.strip() != value or not value
        ):
            raise RequestPolicyError("Use unique valid authentication headers without transport overrides.")
        headers[name.lower()] = value
    try:
        body = encode_json(payload) if config.method != "GET" else None
    except (ValueError, RecursionError, UnicodeError):
        raise RequestPolicyError("Use a finite JSON authentication payload.") from None
    if body is not None:
        if len(body) > 16384:
            raise RequestPolicyError("The authentication payload exceeds 16 KiB.")
        headers["Content-Type"] = "application/json"
    return TokenRequest(destination, config.method, headers, body, None)


def extract(document: dict, path: str):
    value = document
    for part in path.split("."):
        if isinstance(value, list) and part.isdecimal() and int(part) < len(value):
            value = value[int(part)]
        elif isinstance(value, dict) and part in value:
            value = value[part]
        else:
            raise AuthenticationFailure("auth_invalid_response")
    return value


def parse_grant(raw: bytes, config: TokenInput, kind: str) -> AccessGrant:
    try:
        document = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError, UnicodeError):
        raise AuthenticationFailure("auth_invalid_response") from None
    if not isinstance(document, dict):
        raise AuthenticationFailure("auth_invalid_response")
    if kind == "oauth2" and str(document.get("token_type", "")).lower() != "bearer":
        raise AuthenticationFailure("auth_invalid_response")
    token = extract(document, config.token_path)
    if not isinstance(token, str) or len(token) > 2048 or not TOKEN_PATTERN.fullmatch(token):
        raise AuthenticationFailure("auth_invalid_response")
    lifetime = extract(document, config.expiry_path) if config.expiry_path else document.get("expires_in", config.lifetime)
    if isinstance(lifetime, str) and lifetime.isascii() and lifetime.isdecimal() and len(lifetime) <= 10:
        lifetime = int(lifetime)
    if type(lifetime) is not int:
        raise AuthenticationFailure("auth_invalid_response")
    if lifetime <= 0:
        raise AuthenticationFailure("auth_expired")
    return AccessGrant(token, min(lifetime, config.lifetime or MAX_LIFETIME, MAX_LIFETIME))


async def exchange(plan: TokenRequest, address: str, remaining: float) -> bytes:
    authority, pinned = targets.pin_target(plan.endpoint, address)
    headers = plan.headers | {"Host": authority, "Accept-Encoding": "identity", "Accept": "application/json"}
    async with asyncio.timeout(remaining):
        async with httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=remaining) as client:
            async with client.stream(
                plan.method, pinned, headers=headers, content=plan.body, auth=plan.auth,
                extensions={"sni_hostname": plan.endpoint.raw_host.decode("ascii")},
            ) as response:
                if response.status_code in {400, 401, 403}:
                    raise AuthenticationFailure("auth_rejected")
                if not response.is_success:
                    raise AuthenticationFailure("auth_connection")
                if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise AuthenticationFailure("auth_invalid_response")
                raw = bytearray()
                async for chunk in response.aiter_raw():
                    if len(raw) + len(chunk) > MAX_TOKEN_RESPONSE:
                        raise AuthenticationFailure("auth_invalid_response")
                    raw.extend(chunk)
                return bytes(raw)


def acquire_grant(config: TokenInput, kind: str, settings: Settings, deadline: float) -> AccessGrant:
    plan = token_request(config, kind, settings)
    try:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        address = targets.resolve_public(plan.endpoint.raw_host.decode("ascii"), 443, remaining)
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        body = asyncio.run(exchange(plan, address, remaining))
        return parse_grant(body, config, kind)
    except targets.TargetRejected:
        raise AuthenticationFailure("auth_unavailable") from None
    except (TimeoutError, httpx.TimeoutException):
        raise AuthenticationFailure("auth_timeout") from None
    except (OSError, httpx.HTTPError, UnicodeError, ValueError, RecursionError, httpx.StreamError):
        raise AuthenticationFailure("auth_connection") from None
