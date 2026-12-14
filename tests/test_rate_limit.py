import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException, Request, status
from httpx2 import ASGITransport, AsyncClient

from api.core.config import settings
from api.core.database import get_db_session
from api.core.rate_limit import (
    get_client_ip,
    limiter,
    rate_limit_exceeded_handler,
    should_expose_rate_limit_headers,
)
from api.core.security import get_current_user
from api.main import app
from api.models.user import User, UserRole

_RATE_LIMIT_HEADERS = (
    "retry-after",
    "ratelimit-limit",
    "ratelimit-remaining",
    "ratelimit-reset",
)


@pytest.fixture(autouse=True)
def reset_rate_limiter() -> None:
    """Ensure rate limiter memory storage is clean before and after each test."""
    limiter.reset()
    yield
    limiter.reset()


@pytest.fixture
def mock_db() -> AsyncGenerator[AsyncMock, None]:
    """Dependency override fixture for get_db_session."""
    db = AsyncMock()
    db.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    db.execute.return_value = mock_result

    async def _override_get_db() -> AsyncGenerator[AsyncMock, None]:
        yield db

    app.dependency_overrides[get_db_session] = _override_get_db
    yield db
    app.dependency_overrides.pop(get_db_session, None)


def test_get_client_ip_proxy_headers() -> None:
    """Verify get_client_ip prioritizes X-Forwarded-For, then X-Real-IP, then client.host."""
    req_xff = MagicMock(spec=Request)
    req_xff.headers = {"X-Forwarded-For": "203.0.113.195, 70.41.3.18, 150.172.238.178"}
    assert get_client_ip(req_xff) == "203.0.113.195"

    req_real_ip = MagicMock(spec=Request)
    req_real_ip.headers = {"X-Real-IP": "198.51.100.42"}
    assert get_client_ip(req_real_ip) == "198.51.100.42"

    req_direct = MagicMock(spec=Request)
    req_direct.headers = {}
    req_direct.client = MagicMock()
    req_direct.client.host = "192.0.2.10"
    assert get_client_ip(req_direct) == "192.0.2.10"


def test_should_expose_rate_limit_headers_classification() -> None:
    """Verify public, unauthenticated, and security-critical routes never expose headers."""
    # Public / security-critical endpoints (even if Authorization header is sent)
    for path in (
        f"{settings.api_v1_prefix}/auth/login",
        f"{settings.api_v1_prefix}/auth/token",
        f"{settings.api_v1_prefix}/auth/refresh",
        f"{settings.api_v1_prefix}/auth/setup-initial-admin",
        f"{settings.api_v1_prefix}/orders",
        f"{settings.api_v1_prefix}/payments/initialize",
        f"{settings.api_v1_prefix}/products",
    ):
        req = MagicMock(spec=Request)
        req.url.path = path
        req.headers = {"authorization": "Bearer some-token"}
        assert should_expose_rate_limit_headers(req) is False

    # Unauthenticated request to admin endpoint -> False
    req_unauth_admin = MagicMock(spec=Request)
    req_unauth_admin.url.path = f"{settings.api_v1_prefix}/admin/orders"
    req_unauth_admin.headers = {}
    assert should_expose_rate_limit_headers(req_unauth_admin) is False

    # Authenticated request to admin or /auth/me -> True
    for path in (
        f"{settings.api_v1_prefix}/admin/orders",
        f"{settings.api_v1_prefix}/auth/me",
    ):
        req_auth = MagicMock(spec=Request)
        req_auth.url.path = path
        req_auth.headers = {"authorization": "Bearer valid-token"}
        assert should_expose_rate_limit_headers(req_auth) is True


@pytest.mark.asyncio
async def test_auth_login_rate_limit_enforced_silently(mock_db: AsyncMock) -> None:  # noqa: ARG001
    """Verify POST /auth/login enforces 429 without exposing retry rules or headers."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        headers_ip_1 = {"X-Forwarded-For": "198.51.100.10"}

        for _ in range(10):
            resp = await ac.post(
                f"{settings.api_v1_prefix}/auth/login",
                json={"email": "admin@cynshub.com", "password": "wrong"},
                headers=headers_ip_1,
            )
            assert resp.status_code == 401
            for h in _RATE_LIMIT_HEADERS:
                assert h not in resp.headers

        # 11th request from same IP must trigger 429 without leaking rule or headers
        blocked = await ac.post(
            f"{settings.api_v1_prefix}/auth/login",
            json={"email": "admin@cynshub.com", "password": "wrong"},
            headers=headers_ip_1,
        )
        assert blocked.status_code == 429
        body = blocked.json()
        assert body["error"] == "rate_limit_exceeded"
        assert body["detail"] == "Too many requests. Please try again later."
        assert "minute" not in body["detail"].lower()
        for h in _RATE_LIMIT_HEADERS:
            assert h not in blocked.headers

        # A different IP must NOT be affected by IP 1's rate limit
        headers_ip_2 = {"X-Forwarded-For": "198.51.100.11"}
        other_ip_resp = await ac.post(
            f"{settings.api_v1_prefix}/auth/login",
            json={"email": "admin@cynshub.com", "password": "wrong"},
            headers=headers_ip_2,
        )
        assert other_ip_resp.status_code == 401


@pytest.mark.asyncio
async def test_checkout_order_rate_limit_enforced_silently(mock_db: AsyncMock) -> None:  # noqa: ARG001
    """Verify POST /orders enforces 429 without exposing retry rules or headers."""
    valid_order_payload = {
        "customer_name": "Akua Mensah",
        "customer_phone": "0241234567",
        "customer_email": "akua@example.com",
        "delivery_region": "Greater Accra",
        "delivery_address": "12 Boundary Road, East Legon",
        "payment_method": "momo_paystack",
        "items": [
            {
                "product_id": "00000000-0000-0000-0000-000000000001",
                "quantity": 1,
            }
        ],
    }

    with patch(
        "api.routers.v1.orders.OrderService.create_order",
        new_callable=AsyncMock,
        side_effect=HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Product not found"
        ),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as ac:
            headers = {"X-Forwarded-For": "198.51.100.20"}

            for _ in range(10):
                resp = await ac.post(
                    f"{settings.api_v1_prefix}/orders",
                    json=valid_order_payload,
                    headers=headers,
                )
                assert resp.status_code == 404

            blocked = await ac.post(
                f"{settings.api_v1_prefix}/orders",
                json=valid_order_payload,
                headers=headers,
            )
            assert blocked.status_code == 429
            assert blocked.json()["error"] == "rate_limit_exceeded"
            assert "minute" not in blocked.json()["detail"].lower()
            for h in _RATE_LIMIT_HEADERS:
                assert h not in blocked.headers


@pytest.mark.asyncio
async def test_payment_initialize_rate_limit_enforced_silently(
    mock_db: AsyncMock,  # noqa: ARG001
) -> None:
    """Verify POST /payments/initialize enforces 429 without exposing retry rules or headers."""
    valid_payment_payload = {
        "order_reference": "CYN-20261127-TEST",
    }

    with patch(
        "api.routers.v1.payments.payment_service.initialize_paystack_payment",
        new_callable=AsyncMock,
        side_effect=HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Order not found"
        ),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as ac:
            headers = {"X-Forwarded-For": "198.51.100.30"}

            for _ in range(15):
                resp = await ac.post(
                    f"{settings.api_v1_prefix}/payments/initialize",
                    json=valid_payment_payload,
                    headers=headers,
                )
                assert resp.status_code == 404

            blocked = await ac.post(
                f"{settings.api_v1_prefix}/payments/initialize",
                json=valid_payment_payload,
                headers=headers,
            )
            assert blocked.status_code == 429
            assert blocked.json()["error"] == "rate_limit_exceeded"
            assert "minute" not in blocked.json()["detail"].lower()
            for h in _RATE_LIMIT_HEADERS:
                assert h not in blocked.headers


@pytest.mark.asyncio
async def test_authenticated_non_critical_endpoint_exposes_standard_headers() -> None:
    """Verify authenticated admin/profile routes emit standard RateLimit-* and Retry-After headers."""
    admin_user = User(
        id=uuid.uuid4(),
        email="admin@cynshub.com",
        hashed_password="hash",
        full_name="Admin Cynthia",
        role=UserRole.ADMIN,
        is_active=True,
        created_at=datetime.now(UTC),
    )

    async def _override_user() -> User:
        return admin_user

    app.dependency_overrides[get_current_user] = _override_user

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as ac:
            headers = {
                "Authorization": "Bearer test-admin-token",
                "X-Forwarded-For": "198.51.100.40",
            }
            resp = await ac.get(f"{settings.api_v1_prefix}/auth/me", headers=headers)
            assert resp.status_code == 200
            assert "ratelimit-limit" in resp.headers
            assert "ratelimit-remaining" in resp.headers
            assert "ratelimit-reset" in resp.headers
            assert "retry-after" not in resp.headers
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_authenticated_non_critical_429_emits_retry_after_and_no_rule_in_body() -> (
    None
):
    """Verify 429 on authenticated non-critical routes includes Retry-After + RateLimit-* headers without leaking rule in body."""
    from limits import parse as parse_limit
    from slowapi.errors import RateLimitExceeded
    from slowapi.wrappers import Limit

    rate_limit_item = parse_limit("5/minute")
    lim = Limit(
        limit=rate_limit_item,
        key_func=get_client_ip,
        scope=None,
        per_method=False,
        methods=None,
        error_message=None,
        exempt_when=None,
        cost=1,
        override_defaults=False,
    )
    exc = RateLimitExceeded(lim)

    req = MagicMock(spec=Request)
    req.method = "GET"
    req.url.path = f"{settings.api_v1_prefix}/admin/orders"
    req.headers = {
        "authorization": "Bearer valid-token",
        "X-Forwarded-For": "198.51.100.50",
    }
    req.state.view_rate_limit = (rate_limit_item, ["198.51.100.50", "admin_orders"])

    response = await rate_limit_exceeded_handler(req, exc)

    assert response.status_code == 429
    assert (
        response.body
        == b'{"detail":"Too many requests. Please try again later.","error":"rate_limit_exceeded"}'
    )
    assert response.headers["ratelimit-limit"] == "5"
    assert response.headers["ratelimit-remaining"] == "0"
    assert int(response.headers["ratelimit-reset"]) >= 1
    assert int(response.headers["retry-after"]) >= 1
