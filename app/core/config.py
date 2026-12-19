from functools import lru_cache
from typing import Literal
from urllib.parse import quote

from cryptography.fernet import Fernet
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class CompanyConfig(BaseModel):
    """A NAV company served by this API."""

    model_config = {"extra": "forbid"}

    id: str = Field(min_length=1, max_length=50, pattern=r"^[a-z0-9_-]+$")
    title: str = Field(min_length=1, max_length=100)
    nav_url: str
    namespace: str = "urn:microsoft-dynamics-schemas/codeunit/PurchaseApprovalAPI"
    default_domain: str | None = None

    @field_validator("id")
    @classmethod
    def normalize_id(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        title = " ".join(value.split())
        if not title:
            raise ValueError("company title must not be empty")
        return title

    @field_validator("nav_url")
    @classmethod
    def validate_nav_url(cls, value: str) -> str:
        url = value.strip()
        if not url.startswith(("http://", "https://")):
            raise ValueError("company nav_url must start with http:// or https://")
        return url

    @field_validator("namespace")
    @classmethod
    def normalize_namespace(cls, value: str) -> str:
        return value.strip()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Purchase Approval API"
    app_summary: str = "Purchase Order approval and rejection API"
    app_description: str = (
        "REST API for retrieving pending Purchase Orders and approving or "
        "rejecting them. It provides a simple JSON interface for client "
        "applications."
    )
    app_version: str = "1.0.0"
    environment: Literal["development", "staging", "production"] = "development"
    debug: bool = False
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    root_path: str = ""
    api_v1_prefix: str = "/api/v1"
    docs_enabled: bool = True
    docs_local_only: bool = True

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "console"

    nav_base_url: str
    nav_instance: str
    nav_company: str
    nav_service_name: str = "PurchaseApprovalAPI"
    nav_soap_namespace: str = "urn:microsoft-dynamics-schemas/codeunit/PurchaseApprovalAPI"
    nav_soap_url: str | None = None
    nav_connect_timeout: float = 5.0
    nav_read_timeout: float = 30.0
    nav_max_concurrency: int = 2
    nav_retry_read_attempts: int = 1
    nav_verify_ssl: bool = True
    nav_ca_bundle: str | None = None
    nav_max_response_bytes: int = 2_000_000

    default_company_title: str = "ASKU"
    extra_companies: list[CompanyConfig] = Field(default_factory=list)

    auth_default_domain: str | None = None

    session_encryption_key: SecretStr
    session_ttl_minutes: int = 15
    session_absolute_hours: int = 8
    login_rate_limit_attempts: int = 5
    login_rate_limit_window_seconds: int = 900

    cors_origins: list[str] = Field(default_factory=list)
    trusted_hosts: list[str] = Field(default_factory=lambda: ["*"])

    @field_validator("nav_base_url")
    @classmethod
    def normalize_base_url(cls, value: str) -> str:
        return value.strip().rstrip("/")

    @field_validator("nav_instance", "nav_company", "nav_service_name")
    @classmethod
    def strip_slashes(cls, value: str) -> str:
        return value.strip().strip("/")

    @field_validator(
        "nav_soap_url", "nav_ca_bundle", "auth_default_domain", mode="before"
    )
    @classmethod
    def empty_to_none(cls, value: object) -> object:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @field_validator("default_company_title")
    @classmethod
    def normalize_company_title(cls, value: str) -> str:
        title = " ".join(value.split())
        if not title:
            raise ValueError("DEFAULT_COMPANY_TITLE must not be empty")
        return title

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        level = value.strip().upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL")
        return level

    @field_validator("api_v1_prefix")
    @classmethod
    def normalize_api_prefix(cls, value: str) -> str:
        prefix = value.strip()
        if not prefix.startswith("/"):
            prefix = f"/{prefix}"
        return prefix.rstrip("/")

    @field_validator("session_encryption_key")
    @classmethod
    def validate_session_key(cls, value: SecretStr) -> SecretStr:
        try:
            Fernet(value.get_secret_value())
        except Exception as exc:
            raise ValueError("SESSION_ENCRYPTION_KEY must be a valid Fernet key") from exc
        return value

    @model_validator(mode="after")
    def validate_settings(self) -> "Settings":
        if not self.nav_base_url.startswith(("http://", "https://")):
            raise ValueError("NAV_BASE_URL must start with http:// or https://")
        if self.nav_max_concurrency < 1:
            raise ValueError("NAV_MAX_CONCURRENCY must be at least 1")
        if self.nav_connect_timeout <= 0 or self.nav_read_timeout <= 0:
            raise ValueError("NAV timeouts must be greater than 0")
        if self.session_ttl_minutes < 1:
            raise ValueError("SESSION_TTL_MINUTES must be at least 1")
        if self.session_absolute_hours < 1:
            raise ValueError("SESSION_ABSOLUTE_HOURS must be at least 1")
        if self.session_absolute_seconds < self.session_ttl_seconds:
            raise ValueError("SESSION_ABSOLUTE_HOURS must be longer than SESSION_TTL_MINUTES")

        idle_ids = [company.id for company in self.extra_companies]
        if len(idle_ids) != len(set(idle_ids)):
            raise ValueError("EXTRA_COMPANIES contains duplicate company ids")
        if "asku" in idle_ids:
            raise ValueError("EXTRA_COMPANIES must not redefine the default company")

        titles = {self.default_company_title.casefold()}
        titles.update(company.title.casefold() for company in self.extra_companies)
        if len(titles) != len(self.extra_companies) + 1:
            raise ValueError("EXTRA_COMPANIES contains duplicate company titles")
        return self

    @property
    def nav_service_url(self) -> str:
        if self.nav_soap_url:
            return self.nav_soap_url
        instance = quote(self.nav_instance, safe="")
        company = quote(self.nav_company, safe="")
        service = quote(self.nav_service_name, safe="")
        return f"{self.nav_base_url}/{instance}/WS/{company}/Codeunit/{service}"

    @property
    def nav_timeout(self) -> tuple[float, float]:
        return (self.nav_connect_timeout, self.nav_read_timeout)

    @property
    def session_ttl_seconds(self) -> int:
        return self.session_ttl_minutes * 60

    @property
    def session_absolute_seconds(self) -> int:
        return self.session_absolute_hours * 3600


@lru_cache
def get_settings() -> Settings:
    return Settings()
