from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx2 import AsyncClient
from pydantic import ValidationError

from api.core.config import CorsConfig
from api.core.database import get_db_session
from api.core.rate_limit import limiter
from api.main import app


def test_cors_config_defaults() -> None:
    """Verify strict CORS defaults: localhost storefront only, no credentials."""
    cfg = CorsConfig()
    assert cfg.allowed_origins == ["http://localhost:3000"]
    assert cfg.allow_credentials is False
    assert "Authorization" in cfg.allow_headers
    assert "Content-Type" in cfg.allow_headers
    assert "*" not in cfg.allowed_origins


def test_cors_config_parses_comma_separated_origins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify comma-separated storefront + admin subdomain origins are normalized."""
    monkeypatch.setenv(
        "CORS_ORIGINS",
        " https://cynshub.com/ , https://admin.cynshub.com , http://localhost:3000/ ",
    )
    cfg = CorsConfig()
    assert cfg.allowed_origins == [
        "https://cynshub.com",
        "https://admin.cynshub.com",
        "http://localhost:3000",
    ]


def test_cors_config_rejects_wildcard_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wildcard '*' must be rejected to enforce strict CORS."""
    monkeypatch.setenv("CORS_ORIGINS", "*")
    with pytest.raises(ValidationError, match="Wildcard"):
        CorsConfig()


async def test_preflight_allowed_origin(async_client: AsyncClient) -> None:
    """Preflight OPTIONS from an allowed origin succeeds with expected CORS headers."""
    response = await async_client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        },
    )
    assert response.status_code == 200
    assert (
        response.headers.get("access-control-allow-origin") == "http://localhost:3000"
    )
    assert "POST" in response.headers.get("access-control-allow-methods", "")
    assert (
        "authorization"
        in response.headers.get("access-control-allow-headers", "").lower()
    )
    assert "access-control-allow-credentials" not in response.headers


async def test_preflight_disallowed_origin(async_client: AsyncClient) -> None:
    """Preflight OPTIONS from an unlisted origin is rejected without ACAO header."""
    response = await async_client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


async def test_actual_request_allowed_and_disallowed_origin(
    async_client: AsyncClient,
) -> None:
    """Actual requests echo ACAO only for allowed origins, never for disallowed ones."""
    allowed = await async_client.get(
        "/api/v1/",
        headers={"Origin": "http://localhost:3000"},
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "access-control-allow-credentials" not in allowed.headers

    disallowed = await async_client.get(
        "/api/v1/",
        headers={"Origin": "https://evil.example.com"},
    )
    assert "access-control-allow-origin" not in disallowed.headers


async def test_preflight_bypasses_rate_limit(async_client: AsyncClient) -> None:
    """Preflight OPTIONS requests are handled before RateLimitMiddleware."""
    limiter.reset()
    headers = {
        "Origin": "http://localhost:3000",
        "Access-Control-Request-Method": "POST",
        "X-Forwarded-For": "198.51.100.77",
    }
    # Auth limit is 10/minute; 15 preflights must all succeed with 200.
    for _ in range(15):
        response = await async_client.options("/api/v1/auth/login", headers=headers)
        assert response.status_code == 200
        assert (
            response.headers.get("access-control-allow-origin")
            == "http://localhost:3000"
        )


async def test_rate_limited_429_includes_cors_header(
    async_client: AsyncClient,
) -> None:
    """429 responses must still carry Access-Control-Allow-Origin for allowed origins."""
    limiter.reset()
    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_session.execute.return_value = mock_result

    async def _override_db():
        yield mock_session

    app.dependency_overrides[get_db_session] = _override_db
    try:
        headers = {
            "Origin": "http://localhost:3000",
            "X-Forwarded-For": "198.51.100.88",
        }
        last_response = None
        for _ in range(11):
            last_response = await async_client.post(
                "/api/v1/auth/login",
                json={"email": "admin@cynshub.com", "password": "wrong"},
                headers=headers,
            )
        assert last_response is not None
        assert last_response.status_code == 429
        assert (
            last_response.headers.get("access-control-allow-origin")
            == "http://localhost:3000"
        )
    finally:
        app.dependency_overrides.pop(get_db_session, None)
