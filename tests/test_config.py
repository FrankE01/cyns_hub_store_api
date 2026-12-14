import pytest
from pydantic import ValidationError

from api.core.config import Config, get_project_version, get_settings


def test_get_settings() -> None:
    """Verify settings singleton loads expected defaults."""
    settings = get_settings()
    assert isinstance(settings, Config)
    assert settings.api_v1_prefix == "/api/v1"
    assert bool(settings.version)
    assert bool(settings.db.url)
    assert settings.db.pool_size == 5
    assert settings.db.max_overflow == 10
    assert settings.db.pool_timeout == 30.0


def test_get_project_version() -> None:
    """Verify project version is read from pyproject.toml."""
    version = get_project_version()
    assert version == "0.1.0"


def test_production_config_rejects_dev_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-dev environments must reject placeholder secrets and local DB defaults."""
    monkeypatch.setenv("ENV", "production")
    with pytest.raises(ValidationError) as exc_info:
        Config()

    message = str(exc_info.value)
    assert "JWT_SECRET_KEY" in message
    assert "DATABASE_URL" in message
    assert "PAYSTACK_SECRET_KEY" in message
    assert "PAYSTACK_PUBLIC_KEY" in message


def test_production_config_rejects_short_jwt_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-dev environments must enforce a minimum 32-character JWT secret."""
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("JWT_SECRET_KEY", "too-short-secret")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://app:prod_secret@db.internal:5432/cyns_hub"
    )
    monkeypatch.setenv("PAYSTACK_SECRET_KEY", "sk_live_real_key")
    monkeypatch.setenv("PAYSTACK_PUBLIC_KEY", "pk_live_real_key")

    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Config()


def test_production_config_accepts_explicit_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-dev environments pass validation when all required secrets are provided."""
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv(
        "JWT_SECRET_KEY", "prod-secret-key-with-at-least-32-random-characters"
    )
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://app:prod_secret@db.internal:5432/cyns_hub"
    )
    monkeypatch.setenv("PAYSTACK_SECRET_KEY", "sk_live_real_key")
    monkeypatch.setenv("PAYSTACK_PUBLIC_KEY", "pk_live_real_key")

    cfg = Config()
    assert cfg.env == "production"
    assert cfg.jwt_secret_key == "prod-secret-key-with-at-least-32-random-characters"
