import tomllib
from functools import lru_cache
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as pkg_version
from pathlib import Path
from typing import Annotated

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode

PROJECT_ROOT: Path = Path(__file__).resolve().parents[3]


def get_project_version() -> str:
    """Reads version from pyproject.toml (dev) or package metadata (installed)."""
    pyproject_path: Path = PROJECT_ROOT / "pyproject.toml"

    if pyproject_path.is_file():
        try:
            with open(pyproject_path, "rb") as f:
                data = tomllib.load(f)
                if ver := data.get("project", {}).get("version"):
                    return ver
        except Exception:
            pass

    try:
        return pkg_version("api")
    except PackageNotFoundError:
        return "0.1.0"


DEV_DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/cyns_hub"
DEV_JWT_SECRET_KEY = "cyns-hub-super-secret-key-change-in-production-min-32-chars"
DEV_PAYSTACK_SECRET_KEY = "sk_test_mock_secret_key_for_dev"
DEV_PAYSTACK_PUBLIC_KEY = "pk_test_mock_public_key_for_dev"
DEV_CLOUDINARY_CLOUD_NAME = "mock_cloudinary_cloud"
DEV_CLOUDINARY_API_KEY = "mock_cloudinary_api_key"
DEV_CLOUDINARY_API_SECRET = "mock_cloudinary_api_secret"


class DatabaseConfig(BaseSettings):
    """Database connection and connection pool configuration."""

    url: str = Field(
        default=DEV_DATABASE_URL,
        validation_alias=AliasChoices("DATABASE_URL", "database_url"),
        description="Full asyncpg database connection string",
    )
    pool_size: int = Field(
        default=5,
        validation_alias=AliasChoices("DATABASE_POOL_SIZE", "database_pool_size"),
    )
    max_overflow: int = Field(
        default=10,
        validation_alias=AliasChoices("DATABASE_MAX_OVERFLOW", "database_max_overflow"),
    )
    pool_timeout: float = Field(
        default=30.0,
        validation_alias=AliasChoices("DATABASE_POOL_TIMEOUT", "database_pool_timeout"),
    )
    pool_pre_ping: bool = True
    command_timeout: int = 5
    connect_timeout: int = 5


class PaystackConfig(BaseSettings):
    """Paystack payment gateway configuration."""

    secret_key: str = Field(
        default=DEV_PAYSTACK_SECRET_KEY,
        validation_alias=AliasChoices("PAYSTACK_SECRET_KEY", "paystack_secret_key"),
        description="Paystack secret API key",
    )
    public_key: str = Field(
        default=DEV_PAYSTACK_PUBLIC_KEY,
        validation_alias=AliasChoices("PAYSTACK_PUBLIC_KEY", "paystack_public_key"),
        description="Paystack public API key",
    )
    base_url: str = Field(
        default="https://api.paystack.co",
        validation_alias=AliasChoices("PAYSTACK_BASE_URL", "paystack_base_url"),
        description="Paystack base API URL",
    )
    callback_url: str = Field(
        default="http://localhost:3000/checkout/callback",
        validation_alias=AliasChoices("PAYSTACK_CALLBACK_URL", "paystack_callback_url"),
        description="Default redirect URL after payment completion",
    )


class NotificationConfig(BaseSettings):
    """SMS and WhatsApp messaging configuration."""

    enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("NOTIFICATIONS_ENABLED", "notifications_enabled"),
        description="Whether outbound alerts are globally enabled",
    )
    arkesel_api_key: str = Field(
        default="mock_arkesel_api_key",
        validation_alias=AliasChoices("ARKESEL_API_KEY", "arkesel_api_key"),
        description="Arkesel SMS API v2 key",
    )
    arkesel_sender_id: str = Field(
        default="CynsHub",
        validation_alias=AliasChoices("ARKESEL_SENDER_ID", "arkesel_sender_id"),
        description="Approved sender ID on Arkesel dashboard",
    )
    arkesel_sms_url: str = Field(
        default="https://sms.arkesel.com/api/v2/sms/send",
        validation_alias=AliasChoices("ARKESEL_SMS_URL", "arkesel_sms_url"),
        description="Arkesel SMS endpoint",
    )

    whatsapp_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("WHATSAPP_ENABLED", "whatsapp_enabled"),
        description="Whether WhatsApp alerts are active",
    )
    whatsapp_access_token: str = Field(
        default="mock_whatsapp_token",
        validation_alias=AliasChoices("WHATSAPP_ACCESS_TOKEN", "whatsapp_access_token"),
        description="Meta / Arkesel WhatsApp Cloud API access token",
    )
    whatsapp_phone_number_id: str = Field(
        default="mock_phone_number_id",
        validation_alias=AliasChoices(
            "WHATSAPP_PHONE_NUMBER_ID", "whatsapp_phone_number_id"
        ),
        description="Meta WhatsApp business phone number ID",
    )
    whatsapp_api_url: str = Field(
        default="https://graph.facebook.com/v17.0",
        validation_alias=AliasChoices("WHATSAPP_API_URL", "whatsapp_api_url"),
        description="Base WhatsApp Graph API URL",
    )

    admin_alert_phone: str = Field(
        default="+233240000000",
        validation_alias=AliasChoices("ADMIN_ALERT_PHONE", "admin_alert_phone"),
        description="Business owner phone number for admin notifications",
    )
    storefront_url: str = Field(
        default="http://localhost:3000",
        validation_alias=AliasChoices("STOREFRONT_URL", "storefront_url"),
        description="Public storefront URL used in tracking links",
    )


class RateLimitConfig(BaseSettings):
    """API rate limiting configuration."""

    enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("RATE_LIMIT_ENABLED", "rate_limit_enabled"),
        description="Whether request rate limiting is enforced",
    )
    default_limit: str = Field(
        default="200/minute",
        validation_alias=AliasChoices("RATE_LIMIT_DEFAULT", "rate_limit_default"),
        description="Global fallback rate limit",
    )
    auth_limit: str = Field(
        default="10/minute",
        validation_alias=AliasChoices("RATE_LIMIT_AUTH", "rate_limit_auth"),
        description="Strict rate limit for login, token refresh, and admin setup",
    )
    checkout_limit: str = Field(
        default="10/minute",
        validation_alias=AliasChoices("RATE_LIMIT_CHECKOUT", "rate_limit_checkout"),
        description="Rate limit for public order creation",
    )
    payment_limit: str = Field(
        default="15/minute",
        validation_alias=AliasChoices("RATE_LIMIT_PAYMENT", "rate_limit_payment"),
        description="Rate limit for payment initialization, verification, and manual submission",
    )
    tracking_limit: str = Field(
        default="30/minute",
        validation_alias=AliasChoices("RATE_LIMIT_TRACKING", "rate_limit_tracking"),
        description="Rate limit for public order tracking lookups",
    )
    analytics_limit: str = Field(
        default="120/minute",
        validation_alias=AliasChoices("RATE_LIMIT_ANALYTICS", "rate_limit_analytics"),
        description="Rate limit for storefront analytics event ingestion",
    )
    webhook_limit: str = Field(
        default="100/minute",
        validation_alias=AliasChoices("RATE_LIMIT_WEBHOOK", "rate_limit_webhook"),
        description="Rate limit for payment gateway webhook callbacks",
    )


class CorsConfig(BaseSettings):
    """Strict CORS configuration allowing explicit storefront and admin origins."""

    allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"],
        validation_alias=AliasChoices("CORS_ORIGINS", "cors_origins"),
        description="Comma-separated list of allowed storefront and admin origins",
    )
    allow_credentials: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "CORS_ALLOW_CREDENTIALS", "cors_allow_credentials"
        ),
        description="Whether cookies/credentials are allowed (False for Bearer JWT)",
    )
    allow_methods: list[str] = Field(
        default_factory=lambda: ["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        description="Explicit HTTP methods allowed for cross-origin requests",
    )
    allow_headers: list[str] = Field(
        default_factory=lambda: ["Authorization", "Content-Type"],
        description="Explicit request headers allowed for cross-origin requests",
    )
    expose_headers: list[str] = Field(
        default_factory=lambda: [
            "RateLimit-Limit",
            "RateLimit-Remaining",
            "RateLimit-Reset",
            "Retry-After",
        ],
        description="Response headers exposed to browser clients",
    )
    max_age: int = Field(
        default=600,
        description="Preflight cache duration in seconds",
    )

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_allowed_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            raw_origins = value.split(",")
        elif isinstance(value, list):
            raw_origins = value
        else:
            raise ValueError("allowed_origins must be a list or comma-separated string")

        origins = [
            origin.strip().rstrip("/") for origin in raw_origins if origin.strip()
        ]
        if "*" in origins:
            raise ValueError(
                "Wildcard '*' is not permitted in CORS_ORIGINS; specify explicit origins."
            )
        return origins


class MediaConfig(BaseSettings):
    """Cloudinary direct-to-storage media upload configuration."""

    provider: str = Field(
        default="cloudinary",
        validation_alias=AliasChoices("MEDIA_PROVIDER", "media_provider"),
        description="Active media storage provider",
    )
    cloudinary_cloud_name: str = Field(
        default=DEV_CLOUDINARY_CLOUD_NAME,
        validation_alias=AliasChoices("CLOUDINARY_CLOUD_NAME", "cloudinary_cloud_name"),
        description="Cloudinary cloud name",
    )
    cloudinary_api_key: str = Field(
        default=DEV_CLOUDINARY_API_KEY,
        validation_alias=AliasChoices("CLOUDINARY_API_KEY", "cloudinary_api_key"),
        description="Cloudinary API key",
    )
    cloudinary_api_secret: str = Field(
        default=DEV_CLOUDINARY_API_SECRET,
        validation_alias=AliasChoices("CLOUDINARY_API_SECRET", "cloudinary_api_secret"),
        description="Cloudinary API secret used to sign upload payloads",
    )
    max_file_size_bytes: int = Field(
        default=5 * 1024 * 1024,
        validation_alias=AliasChoices(
            "MEDIA_MAX_FILE_SIZE_BYTES", "media_max_file_size_bytes"
        ),
        description="Maximum allowed upload size in bytes (default 5 MB)",
    )


class Config(BaseSettings):
    """Global application settings."""

    version: str = Field(default_factory=get_project_version)
    api_v1_prefix: str = "/api/v1"
    env: str = "development"
    debug: bool = False
    log_level: str = "INFO"
    json_logs: bool = False

    # Separated Database Sub-configuration
    db: DatabaseConfig = Field(default_factory=DatabaseConfig)

    # Paystack Payment Gateway
    paystack: PaystackConfig = Field(default_factory=PaystackConfig)

    # Notifications & Alerts
    notifications: NotificationConfig = Field(default_factory=NotificationConfig)

    # Rate Limiting
    rate_limit: RateLimitConfig = Field(default_factory=RateLimitConfig)

    # Media Storage (Cloudinary)
    media: MediaConfig = Field(default_factory=MediaConfig)

    # CORS
    cors: CorsConfig = Field(default_factory=CorsConfig)

    # Authentication & Security
    jwt_secret_key: str = DEV_JWT_SECRET_KEY
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7

    @model_validator(mode="after")
    def validate_non_dev_secrets(self) -> "Config":
        """Reject placeholder secrets and local defaults outside dev/test environments."""
        if self.env.lower() in {"development", "dev", "test", "testing"}:
            return self

        errors: list[str] = []
        if self.jwt_secret_key == DEV_JWT_SECRET_KEY or len(self.jwt_secret_key) < 32:
            errors.append(
                "JWT_SECRET_KEY must be set to a unique secret of at least 32 characters in non-dev environments."
            )
        if self.db.url == DEV_DATABASE_URL:
            errors.append(
                "DATABASE_URL must be explicitly configured in non-dev environments."
            )
        if self.paystack.secret_key == DEV_PAYSTACK_SECRET_KEY:
            errors.append(
                "PAYSTACK_SECRET_KEY must not use the dev placeholder in non-dev environments."
            )
        if self.paystack.public_key == DEV_PAYSTACK_PUBLIC_KEY:
            errors.append(
                "PAYSTACK_PUBLIC_KEY must not use the dev placeholder in non-dev environments."
            )
        if errors:
            raise ValueError("Invalid non-dev configuration: " + " ".join(errors))
        return self


@lru_cache
def get_settings() -> Config:
    return Config()


settings = get_settings()
