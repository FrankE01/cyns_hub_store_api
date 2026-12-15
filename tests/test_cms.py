import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx2 import AsyncClient

from api.core.database import get_db_session
from api.core.security import get_current_user
from api.main import app
from api.models.catalog import Product, ProductAvailability, ProductVariant
from api.models.cms import StoreSetting
from api.models.user import User, UserRole
from api.schemas.order import QuoteRequest
from api.services.cms import STOREFRONT_SETTING_KEY
from api.services.order import OrderService


@pytest.fixture
def mock_db() -> AsyncGenerator[AsyncMock, None]:
    db = AsyncMock()
    db.add = MagicMock()
    empty_result = MagicMock()
    empty_result.scalar_one_or_none.return_value = None
    db.execute.return_value = empty_result

    async def _override_db() -> AsyncGenerator[AsyncMock, None]:
        yield db

    app.dependency_overrides[get_db_session] = _override_db
    yield db
    app.dependency_overrides.pop(get_db_session, None)


@pytest.fixture
def admin_user() -> User:
    return User(
        id=uuid.uuid4(),
        email="admin@cynshub.com",
        hashed_password="hash",
        full_name="Admin Cynthia",
        role=UserRole.ADMIN,
        is_active=True,
    )


@pytest.mark.asyncio
async def test_public_get_storefront_config_returns_defaults(
    async_client: AsyncClient,
    mock_db: AsyncMock,  # noqa: ARG001
) -> None:
    """GET /api/v1/storefront/config returns storefront-aligned defaults when unseeded."""
    response = await async_client.get("/api/v1/storefront/config")
    assert response.status_code == 200
    data = response.json()
    assert data["announcement"]["enabled"] is True
    assert data["hero"]["cta_link"] == "/shop"
    assert len(data["curated_collections"]) == 2
    assert Decimal(data["policies"]["accra_delivery_fee"]) == Decimal("35.00")
    assert Decimal(data["policies"]["outside_accra_delivery_fee"]) == Decimal("65.00")
    assert Decimal(data["policies"]["free_delivery_threshold"]) == Decimal("600.00")


@pytest.mark.asyncio
async def test_admin_patch_storefront_config_requires_auth(
    async_client: AsyncClient,
    mock_db: AsyncMock,  # noqa: ARG001
) -> None:
    """PATCH /api/v1/admin/cms/storefront rejects unauthenticated requests."""
    response = await async_client.patch(
        "/api/v1/admin/cms/storefront",
        json={"announcement": {"enabled": False, "text": "Closed"}},
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_admin_patch_storefront_config_partial_update(
    async_client: AsyncClient,
    mock_db: AsyncMock,
    admin_user: User,
) -> None:
    """PATCH /api/v1/admin/cms/storefront merges partial updates and persists them."""
    app.dependency_overrides[get_current_user] = lambda: admin_user
    try:
        response = await async_client.patch(
            "/api/v1/admin/cms/storefront",
            json={
                "policies": {
                    "free_delivery_threshold": "750.00",
                    "accra_delivery_fee": "40.00",
                    "outside_accra_delivery_fee": "80.00",
                    "whatsapp_number": "233249999999",
                    "momo_number": "024 999 9999",
                    "momo_account_name": "CYN'S HUB LTD",
                }
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert Decimal(data["policies"]["accra_delivery_fee"]) == Decimal("40.00")
        assert Decimal(data["policies"]["free_delivery_threshold"]) == Decimal("750.00")
        assert data["policies"]["momo_account_name"] == "CYN'S HUB LTD"
        # Untouched sections retain their defaults
        assert data["announcement"]["enabled"] is True
        assert len(data["curated_collections"]) == 2
        mock_db.add.assert_called_once()
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_admin_patch_rejects_negative_delivery_fee(
    async_client: AsyncClient,
    mock_db: AsyncMock,  # noqa: ARG001
    admin_user: User,
) -> None:
    """Negative delivery fees or thresholds are rejected with 422."""
    app.dependency_overrides[get_current_user] = lambda: admin_user
    try:
        response = await async_client.patch(
            "/api/v1/admin/cms/storefront",
            json={
                "policies": {
                    "free_delivery_threshold": "600.00",
                    "accra_delivery_fee": "-10.00",
                    "outside_accra_delivery_fee": "65.00",
                }
            },
        )
        assert response.status_code == 422
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_order_quote_uses_persisted_cms_delivery_policies(
    mock_db: AsyncMock,
) -> None:
    """OrderService.calculate_quote picks up delivery fees from persisted CMS settings."""
    prod_id = uuid.uuid4()
    var_id = uuid.uuid4()
    product = Product(
        id=prod_id,
        name="Satin Slip Dress",
        slug="satin-slip-dress",
        description="Evening wear.",
        price=Decimal("200.00"),
        availability_status=ProductAvailability.AVAILABLE,
        is_featured=False,
        variants=[
            ProductVariant(
                id=var_id,
                product_id=prod_id,
                sku="SAT-SLP-M",
                size="M",
                color="Champagne",
                color_hex="#F7E7CE",
                stock_quantity=10,
                is_active=True,
            )
        ],
        images=[],
    )
    mock_db.get.return_value = product

    persisted_setting = StoreSetting(
        id=uuid.uuid4(),
        key=STOREFRONT_SETTING_KEY,
        value={
            "policies": {
                "free_delivery_threshold": "800.00",
                "accra_delivery_fee": "45.00",
                "outside_accra_delivery_fee": "90.00",
                "whatsapp_number": "233240000000",
                "momo_number": "024 123 4567",
                "momo_account_name": "CYN'S HUB",
            }
        },
        updated_at=datetime.now(UTC),
    )
    setting_result = MagicMock()
    setting_result.scalar_one_or_none.return_value = persisted_setting
    mock_db.execute.return_value = setting_result

    quote = await OrderService.calculate_quote(
        mock_db,
        QuoteRequest(
            items=[{"product_id": prod_id, "variant_id": var_id, "quantity": 1}],
            delivery_region="Greater Accra",
        ),
    )
    assert quote.subtotal == Decimal("200.00")
    assert quote.delivery_fee == Decimal("45.00")
    assert quote.total == Decimal("245.00")
    assert quote.free_delivery_applied is False
