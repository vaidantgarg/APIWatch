import json
import re
from typing import Annotated, Literal
from urllib.parse import unquote, urlencode, urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator
from pydantic.alias_generators import to_camel

from backend.config import StaticCredential, Settings

Method = Literal["GET", "HEAD", "POST", "PUT", "PATCH"]
READ_METHODS = {"GET", "HEAD"}
WRITE_METHODS = {"POST", "PUT", "PATCH"}
MAX_REQUEST_BODY = 16 * 1024
MAX_HEADERS = 8 * 1024
MAX_QUERY = 2 * 1024
MAX_ASSERTION_BODY = 64 * 1024
HEADER_NAME = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")
RESERVED_HEADERS = {
    "host", "connection", "contentlength", "transferencoding", "upgrade",
    "keepalive", "te", "trailer", "expect", "acceptencoding", "http2settings",
    "forwarded", "xforwardedfor", "xforwardedhost", "xforwardedproto",
    "xhttpmethod", "xhttpmethodoverride", "xmethodoverride", "xoriginalurl", "xrewriteurl",
}
SENSITIVE_NAMES = {
    "auth", "xauth", "authorization", "basicauth", "cookie", "setcookie", "key", "methodoverride",
    "password", "passwd", "passphrase", "secret", "token", "credential", "credentials",
    "sessionid", "privatekey", "apitoken", "apikey", "clientsecret", "jwt", "method",
}


class RequestPolicyError(ValueError):
    pass


def normalized_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def sensitive_name(name: str) -> bool:
    normalized = normalized_name(name)
    return normalized in SENSITIVE_NAMES or normalized.startswith("proxy") or normalized.endswith(
        ("authorization", "password", "secret", "token", "apikey", "privatekey", "cookie", "credential"),
    )


def sensitive_json_key(value: JsonValue) -> bool:
    if isinstance(value, dict):
        return any(sensitive_name(name) or sensitive_json_key(item) for name, item in value.items())
    return isinstance(value, list) and any(sensitive_json_key(item) for item in value)


def check_header_value(value: str) -> bool:
    return all(32 <= ord(character) < 127 for character in value)


class RequestModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class Entry(RequestModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    value: Annotated[str, StringConstraints(max_length=2048)]


class Authorization(RequestModel):
    kind: Literal["none", "bearer", "api_key", "basic", "dynamic", "oauth2"] = "none"
    credential_ref: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")] | None = None

    @model_validator(mode="after")
    def validate_reference(self) -> "Authorization":
        needs_reference = self.kind != "none"
        if bool(self.credential_ref) != needs_reference:
            raise ValueError("Select an authentication type and a server-managed reference together.")
        return self


class ResponseAssertion(RequestModel):
    kind: Literal["json_equals", "json_exists", "contains_text"]
    path: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+){0,7}$", max_length=160)] | None = None
    value: JsonValue = None

    @model_validator(mode="after")
    def validate_assertion(self) -> "ResponseAssertion":
        if self.kind == "contains_text":
            if self.path is not None or not isinstance(self.value, str) or not 1 <= len(self.value) <= 512:
                raise ValueError("A text assertion requires 1 to 512 characters and no JSON path.")
        elif not self.path or any(sensitive_name(part) for part in self.path.split(".")):
            raise ValueError("Use a dotted path to a non-sensitive JSON field.")
        elif self.kind == "json_equals":
            if "value" not in self.model_fields_set:
                raise ValueError("A JSON equality assertion requires a comparison value.")
        elif self.value is not None:
            raise ValueError("JSON existence assertions do not take a comparison value.")
        return self


class RequestConfig(RequestModel):
    headers: list[Entry] = Field(default_factory=list, max_length=20)
    params: list[Entry] = Field(default_factory=list, max_length=20)
    authorization: Authorization = Field(default_factory=Authorization)
    json_body: JsonValue = None
    assertions: list[ResponseAssertion] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def validate_request_data(self) -> "RequestConfig":
        seen = set()
        for header in self.headers:
            name = header.name.casefold()
            if (
                not HEADER_NAME.fullmatch(name) or not check_header_value(header.value)
                or normalized_name(name) in RESERVED_HEADERS or sensitive_name(name) or name in seen
            ):
                raise ValueError("Use unique, non-sensitive headers without overriding transport headers.")
            seen.add(name)
        if any(sensitive_name(param.name) for param in self.params):
            raise ValueError("Use non-sensitive query parameters. Store authentication in a credential reference.")
        if len(urlencode([(param.name, param.value) for param in self.params]).encode()) > MAX_QUERY:
            raise ValueError("The encoded query exceeds 2 KiB.")
        if sum(len(header.name) + len(header.value) + 4 for header in self.headers) > MAX_HEADERS:
            raise ValueError("Custom headers exceed 8 KiB.")
        try:
            payload_size = len(encode_json(self.json_body))
            assertion_size = sum(len(encode_json(item.value)) for item in self.assertions)
        except (ValueError, RecursionError) as error:
            raise ValueError("Use finite JSON values within the supported nesting limit.") from error
        if payload_size > MAX_REQUEST_BODY or assertion_size > MAX_REQUEST_BODY:
            raise ValueError("JSON body and comparison values each have a 16 KiB limit.")
        if sensitive_json_key(self.json_body) or any(sensitive_json_key(item.value) for item in self.assertions):
            raise ValueError("Use non-sensitive JSON fields in bodies and assertions.")
        return self

    def validate_method(self, method: str) -> None:
        if method not in READ_METHODS | WRITE_METHODS:
            raise RequestPolicyError("Choose GET, HEAD, POST, PUT, or PATCH.")
        if method in READ_METHODS and self.json_body is not None:
            raise RequestPolicyError("Choose POST, PUT, or PATCH to send a JSON body.")
        if method == "HEAD" and self.assertions:
            raise RequestPolicyError("Body assertions require a method that returns a response body.")


def encode_json(value: JsonValue) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def validate_no_inline_secrets(config: RequestConfig, settings: Settings) -> None:
    database_password = urlsplit(settings.database_url.get_secret_value()).password if settings.database_url else None
    protected = [settings.profile_key, settings.jwt_secret, settings.smtp_password, settings.gemini_api_key]
    protected.extend(credential.secret for credential in settings.monitor_credentials.values())
    values = [secret.get_secret_value() for secret in protected if secret]
    if database_password:
        values.append(unquote(database_password))
    saved = config.model_dump_json()
    if any(len(value) >= 8 and json.dumps(value, ensure_ascii=False)[1:-1] in saved for value in values):
        raise RequestPolicyError("A server-managed secret was included in the request fields. Use a credential reference.")


def authorize_request(
    url: httpx.URL, method: str, config: RequestConfig, settings: Settings, credential: StaticCredential | None,
) -> tuple[dict[str, str], httpx.Auth | None]:
    config.validate_method(method)
    validate_no_inline_secrets(config, settings)
    if method in WRITE_METHODS and method not in settings.approved_write_methods.get(str(url), ()):
        raise RequestPolicyError("This HTTP method requires explicit approval for the exact test endpoint.")
    reference = config.authorization
    if reference.kind == "none":
        return {}, None
    if (
        url.scheme != "https"
        or credential is None
        or credential.kind != ("bearer" if reference.kind in {"dynamic", "oauth2"} else reference.kind)
        or credential.url != str(url)
    ):
        raise RequestPolicyError("The credential reference is unavailable for this account, endpoint, or authentication type.")
    secret = credential.secret.get_secret_value()
    if not secret or len(secret.encode("utf-8")) > 2048:
        raise RequestPolicyError("The server-managed credential is invalid.")
    if reference.kind == "basic":
        username = credential.username.get_secret_value() if credential.username else ""
        if not username or ":" in username or not check_header_value(username) or len(username) > 256:
            raise RequestPolicyError("The server-managed Basic credential is invalid.")
        return {}, httpx.BasicAuth(username, secret)
    if not check_header_value(secret) or secret != secret.strip():
        raise RequestPolicyError("The server-managed credential is invalid.")
    if credential.kind == "bearer":
        if " " in secret:
            raise RequestPolicyError("Bearer authentication accepts the token value only.")
        return {"Authorization": f"Bearer {secret}"}, None
    name = credential.header_name
    if (
        not HEADER_NAME.fullmatch(name) or not normalized_name(name) or normalized_name(name) in RESERVED_HEADERS
        or name.lower().startswith("proxy") or normalized_name(name) in {"contenttype", "accept"}
    ):
        raise RequestPolicyError("The server-managed API key header is invalid.")
    if normalized_name(name) in {"authorization", "cookie", "setcookie"} or any(
        header.name.casefold() == name.casefold() for header in config.headers
    ):
        raise RequestPolicyError("The server-managed API key header conflicts with request headers.")
    return {name: secret}, None


def assertions_pass(assertions: list[ResponseAssertion], text: str) -> bool:
    document = None
    if any(assertion.kind != "contains_text" for assertion in assertions):
        try:
            document = json.loads(text)
        except (ValueError, RecursionError):
            return False
    for assertion in assertions:
        if assertion.kind == "contains_text":
            if not isinstance(assertion.value, str) or assertion.value not in text:
                return False
            continue
        field = document
        for segment in (assertion.path or "").split("."):
            if isinstance(field, dict) and segment in field:
                field = field[segment]
            elif isinstance(field, list) and segment.isdecimal() and int(segment) < len(field):
                field = field[int(segment)]
            else:
                return False
        if assertion.kind == "json_equals":
            try:
                if json.dumps(field, sort_keys=True, allow_nan=False) != json.dumps(assertion.value, sort_keys=True, allow_nan=False):
                    return False
            except (ValueError, RecursionError):
                return False
    return True
