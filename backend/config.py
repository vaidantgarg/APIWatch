from functools import lru_cache
from os import environ
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class StaticCredential(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    url: str
    kind: Literal["bearer", "api_key", "basic"]
    secret: SecretStr
    username: SecretStr | None = None
    header_name: str = "X-API-Key"


class MonitorCredential(StaticCredential):
    """Offline import only. Scheduled execution cannot resolve this by email."""
    owner_email: str


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="APIWATCH_", env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: SecretStr | None = None
    jwt_secret: SecretStr | None = None
    approved_urls: list[str] = Field(default_factory=list)
    approved_write_methods: dict[str, list[Literal["POST", "PUT", "PATCH"]]] = Field(default_factory=dict)
    profile_key: SecretStr | None = Field(default=None, repr=False)
    profile_key_version: int = Field(default=1, ge=1)
    approved_auth_urls: list[str] = Field(default_factory=list)
    monitor_credentials: dict[str, MonitorCredential] = Field(default_factory=dict, repr=False)
    monitor_limit: int = Field(default=20, ge=1, le=100)
    retention_days: int = Field(default=90, ge=1, le=365)
    worker_concurrency: int = Field(default=4, ge=1, le=16)
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_from: str = ""
    smtp_username: str = ""
    smtp_password: SecretStr | None = None
    public_app_origin: HttpUrl | None = None
    gemini_api_key: SecretStr | None = None
    gemini_model: str = ""

    @field_validator("public_app_origin", mode="before")
    @classmethod
    def empty_origin(cls, value):
        return value or None

    @field_validator("public_app_origin")
    @classmethod
    def validate_app_origin(cls, origin: HttpUrl | None) -> HttpUrl | None:
        if origin is None:
            return None
        if (
            origin.username is not None or origin.password is not None
            or origin.path not in ("", "/") or origin.query is not None or origin.fragment is not None
            or (origin.scheme != "https" and origin.host not in {"localhost", "127.0.0.1", "[::1]"})
        ):
            raise ValueError("Set an HTTPS origin without credentials or a path. HTTP is allowed on loopback.")
        return origin

    def postgres_url(self) -> str:
        url = self.database_url.get_secret_value() if self.database_url else ""
        if not url.startswith("postgresql+psycopg://"):
            raise RuntimeError("Set APIWATCH_DATABASE_URL to a PostgreSQL psycopg URL.")
        return url

    def signing_key(self) -> str:
        key = self.jwt_secret.get_secret_value() if self.jwt_secret else ""
        if len(key.encode("utf-8")) < 32:
            raise RuntimeError("Set APIWATCH_JWT_SECRET to a random secret of at least 32 bytes.")
        return key


@lru_cache
def get_settings() -> Settings:
    extra_env_file = environ.get("APIWATCH_ENV_FILE")
    return Settings(_env_file=(".env", extra_env_file) if extra_env_file else ".env")
