import hashlib
import hmac
import json
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx2 import AsyncClient

from api.core.config import settings
from api.core.database import get_db_session
from api.core.rate_limit import limiter
from api.core.security import get_current_user
from api.main import app
from api.models.catalog import (
    PreorderCampaign,
    Product,
    ProductAvailability,
    ProductVariant,
)
from api.models.order import (
    FulfillmentStatus,
    Order,
    OrderItem,
    OrderStatusHistory,
    PaymentMethod,
    PaymentStatus,
)
from api.models.payment import Payment
from api.models.user import User, UserRole


class StatefulTestDB:
    """Lightweight in-memory AsyncSession stand-in for E2E router lifecycle tests."""

    def __init__(self) -> None:
        self.products: dict[uuid.UUID, Product] = {}
        self.variants: dict[uuid.UUID, ProductVariant] = {}
        self.orders: dict[uuid.UUID, Order] = {}
        self.payments: dict[uuid.UUID, Payment] = {}
        self.added: list[object] = []

    def seed_product(self, product: Product) -> None:
        self.products[product.id] = product
        for variant in product.variants:
            self.variants[variant.id] = variant

    def add(self, obj: object) -> None:
        self.added.append(obj)
        now = datetime.now(UTC)
        if getattr(obj, "id", None) is None and hasattr(obj, "id"):
            obj.id = uuid.uuid4()  # type: ignore[attr-defined]
        if hasattr(obj, "created_at") and getattr(obj, "created_at", None) is None:
            obj.created_at = now  # type: ignore[attr-defined]
        if hasattr(obj, "updated_at") and getattr(obj, "updated_at", None) is None:
            obj.updated_at = now  # type: ignore[attr-defined]

        if isinstance(obj, Order):
            if obj.items is None:
                obj.items = []
            if obj.status_history is None:
                obj.status_history = []
            self.orders[obj.id] = obj
        elif isinstance(obj, OrderItem):
            order = self.orders.get(obj.order_id)
            if order is not None and obj not in order.items:
                order.items.append(obj)
        elif isinstance(obj, OrderStatusHistory):
            order = self.orders.get(obj.order_id)
            if order is not None and obj not in order.status_history:
                order.status_history.append(obj)
        elif isinstance(obj, Payment):
            self.payments[obj.id] = obj

    async def get(self, model: type, pk: uuid.UUID, **_kwargs: object) -> object | None:
        if model is Product:
            return self.products.get(pk)
        if model is ProductVariant:
            return self.variants.get(pk)
        if model is Order:
            return self.orders.get(pk)
        if model is Payment:
            return self.payments.get(pk)
        return None

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def refresh(self, _obj: object) -> None:
        return None

    async def scalar(self, statement: object) -> object | None:
        result = await self.execute(statement)
        return result.scalar_one_or_none()

    async def execute(self, statement: object) -> MagicMock:
        """Resolves common ORM queries by inspecting compiled params."""
        result = MagicMock()
        compiled = statement.compile()  # type: ignore[attr-defined]
        params = compiled.params
        sql = str(compiled).lower()

        if "from payments" in sql:
            for payment in self.payments.values():
                if (
                    payment.provider_reference in params.values()
                    or payment.id in params.values()
                ):
                    result.scalar_one_or_none.return_value = payment
                    return result
            result.scalar_one_or_none.return_value = None
            return result

        if "from orders" in sql:
            for order in self.orders.values():
                if order.reference in params.values() or order.id in params.values():
                    result.scalar_one_or_none.return_value = order
                    return result
            result.scalar_one_or_none.return_value = None
            return result

        if "from products" in sql:
            for product in self.products.values():
                if product.id in params.values() or product.slug in params.values():
                    result.scalar_one_or_none.return_value = product
                    return result
            result.scalar_one_or_none.return_value = None
            return result

        result.scalar_one_or_none.return_value = None
        return result


@pytest.fixture
def e2e_db() -> AsyncGenerator[StatefulTestDB, None]:
    limiter.reset()
    db = StatefulTestDB()

    async def _override_db() -> AsyncGenerator[StatefulTestDB, None]:
        yield db

    admin = User(
        id=uuid.uuid4(),
        email="admin@cynshub.com",
        hashed_password="hash",
        full_name="Admin Cynthia",
        role=UserRole.ADMIN,
        is_active=True,
    )

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_current_user] = lambda: admin
    yield db
    app.dependency_overrides.pop(get_db_session, None)
    app.dependency_overrides.pop(get_current_user, None)


def _make_instock_product() -> tuple[Product, ProductVariant]:
    prod_id = uuid.uuid4()
    var_id = uuid.uuid4()
    variant = ProductVariant(
        id=var_id,
        product_id=prod_id,
        sku="SILK-DRS-M",
        size="M",
        color="Emerald",
        color_hex="#046307",
        stock_quantity=5,
        is_active=True,
    )
    product = Product(
        id=prod_id,
        name="Emerald Silk Dress",
        slug="emerald-silk-dress",
        description="Handcrafted silk dress.",
        price=Decimal("200.00"),
        availability_status=ProductAvailability.AVAILABLE,
        is_featured=True,
        variants=[variant],
        images=[],
    )
    return product, variant


def _make_preorder_product() -> tuple[Product, ProductVariant, PreorderCampaign]:
    prod_id = uuid.uuid4()
    var_id = uuid.uuid4()
    variant = ProductVariant(
        id=var_id,
        product_id=prod_id,
        sku="KNT-SET-L",
        size="L",
        color="Gold",
        color_hex="#D4AF37",
        stock_quantity=0,
        is_active=True,
    )
    campaign = PreorderCampaign(
        id=uuid.uuid4(),
        product_id=prod_id,
        order_deadline=datetime.now(UTC) + timedelta(days=7),
        expected_delivery_date=datetime.now(UTC) + timedelta(days=21),
        max_order_limit=50,
        current_orders_count=0,
        terms_note="Ships in 3 weeks.",
        is_active=True,
    )
    product = Product(
        id=prod_id,
        name="Royal Kente Two-Piece",
        slug="royal-kente-two-piece",
        description="Made-to-order Kente set.",
        price=Decimal("300.00"),
        availability_status=ProductAvailability.PREORDER,
        is_featured=True,
        variants=[variant],
        images=[],
        preorder_campaign=campaign,
    )
    return product, variant, campaign


@pytest.mark.asyncio
async def test_e2e_instock_paystack_purchase_to_completion(
    async_client: AsyncClient,
    e2e_db: StatefulTestDB,
) -> None:
    """Full lifecycle: quote -> order -> Paystack init -> HMAC webhook -> fulfillment -> tracking."""
    product, variant = _make_instock_product()
    e2e_db.seed_product(product)

    # 1. Checkout quote (2 x 200 GHS = 400 GHS + 35 GHS Accra delivery = 435 GHS)
    quote_resp = await async_client.post(
        "/api/v1/checkout/quote",
        json={
            "items": [
                {
                    "product_id": str(product.id),
                    "variant_id": str(variant.id),
                    "quantity": 2,
                }
            ],
            "delivery_region": "Greater Accra",
        },
    )
    assert quote_resp.status_code == 200
    quote = quote_resp.json()
    assert Decimal(quote["subtotal"]) == Decimal("400.00")
    assert Decimal(quote["delivery_fee"]) == Decimal("35.00")
    assert Decimal(quote["total"]) == Decimal("435.00")

    # 2. Submit order (stock decrements 5 -> 3)
    with patch(
        "api.services.notification.notification_service.notify_order_created",
        new_callable=AsyncMock,
    ) as mock_placed_notify:
        order_resp = await async_client.post(
            "/api/v1/orders",
            json={
                "customer_name": "Ama Serwaa",
                "customer_phone": "+233241234567",
                "customer_email": "ama@example.com",
                "delivery_region": "Greater Accra",
                "delivery_address": "14 Oxford Street, Osu",
                "payment_method": PaymentMethod.MOMO_PAYSTACK.value,
                "items": [
                    {
                        "product_id": str(product.id),
                        "variant_id": str(variant.id),
                        "quantity": 2,
                    }
                ],
            },
        )
    assert order_resp.status_code == 201
    order_data = order_resp.json()
    order_id = order_data["id"]
    order_ref = order_data["reference"]
    assert order_ref.startswith("CYN-")
    assert order_data["fulfillment_status"] == FulfillmentStatus.AWAITING_PAYMENT.value
    assert order_data["payment_status"] == PaymentStatus.PENDING.value
    assert variant.stock_quantity == 3
    mock_placed_notify.assert_awaited_once()

    # 3. Initialize Paystack payment
    paystack_ref = f"PAY-{order_ref}"
    with patch(
        "api.services.paystack.PaystackService.initialize_transaction",
        new_callable=AsyncMock,
        return_value={
            "authorization_url": "https://checkout.paystack.com/e2e-test",
            "access_code": "acc_e2e_123",
            "reference": paystack_ref,
        },
    ):
        init_resp = await async_client.post(
            "/api/v1/payments/initialize",
            json={"order_reference": order_ref},
        )
    assert init_resp.status_code == 201
    init_data = init_resp.json()
    assert init_data["authorization_url"] == "https://checkout.paystack.com/e2e-test"
    provider_ref = init_data["reference"]

    # 4. Deliver signed Paystack charge.success webhook
    webhook_payload = {
        "event": "charge.success",
        "data": {
            "reference": provider_ref,
            "status": "success",
            "amount": 42500,
            "currency": "GHS",
            "channel": "mobile_money",
        },
    }
    raw_body = json.dumps(webhook_payload).encode("utf-8")
    signature = hmac.new(
        settings.paystack.secret_key.encode("utf-8"),
        raw_body,
        hashlib.sha512,
    ).hexdigest()

    with patch(
        "api.services.notification.notification_service.notify_payment_confirmed",
        new_callable=AsyncMock,
    ) as mock_paid_notify:
        webhook_resp = await async_client.post(
            "/api/v1/payments/webhook",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "x-paystack-signature": signature,
            },
        )
    assert webhook_resp.status_code == 200
    order_obj = e2e_db.orders[uuid.UUID(order_id)]
    assert order_obj.payment_status == PaymentStatus.PAID
    assert order_obj.fulfillment_status == FulfillmentStatus.PROCESSING
    mock_paid_notify.assert_awaited_once()

    # 5. Admin walks order through fulfillment to COMPLETED
    with (
        patch(
            "api.services.notification.notification_service.notify_out_for_delivery",
            new_callable=AsyncMock,
        ) as mock_dispatch_notify,
        patch(
            "api.services.notification.notification_service.notify_order_completed",
            new_callable=AsyncMock,
        ) as mock_complete_notify,
    ):
        for next_status in (
            FulfillmentStatus.READY_FOR_DISPATCH,
            FulfillmentStatus.OUT_FOR_DELIVERY,
            FulfillmentStatus.COMPLETED,
        ):
            status_resp = await async_client.patch(
                f"/api/v1/admin/orders/{order_id}/status",
                json={"status": next_status.value},
            )
            assert status_resp.status_code == 200
            assert status_resp.json()["fulfillment_status"] == next_status.value
    mock_dispatch_notify.assert_awaited_once()
    mock_complete_notify.assert_awaited_once()

    # 6. Public order tracking reflects COMPLETED + full audit trail
    track_resp = await async_client.get(
        f"/api/v1/orders/{order_ref}",
        params={"phone": "+233241234567"},
    )
    assert track_resp.status_code == 200
    tracked = track_resp.json()
    assert tracked["fulfillment_status"] == FulfillmentStatus.COMPLETED.value
    assert tracked["payment_status"] == PaymentStatus.PAID.value
    assert len(tracked["status_history"]) >= 4


@pytest.mark.asyncio
async def test_e2e_preorder_manual_momo_verification(
    async_client: AsyncClient,
    e2e_db: StatefulTestDB,
) -> None:
    """Pre-order lifecycle: create pre-order -> manual MoMo submit -> admin verify -> PREORDER_HOLD."""
    product, variant, campaign = _make_preorder_product()
    e2e_db.seed_product(product)

    with patch(
        "api.services.notification.notification_service.notify_order_created",
        new_callable=AsyncMock,
    ):
        order_resp = await async_client.post(
            "/api/v1/orders",
            json={
                "customer_name": "Kofi Mensah",
                "customer_phone": "+233501234567",
                "customer_email": "kofi@example.com",
                "delivery_region": "Ashanti",
                "delivery_address": "Adum, Kumasi",
                "payment_method": PaymentMethod.DIRECT_MOMO.value,
                "items": [
                    {
                        "product_id": str(product.id),
                        "variant_id": str(variant.id),
                        "quantity": 2,
                    }
                ],
            },
        )
    assert order_resp.status_code == 201
    order_data = order_resp.json()
    assert order_data["is_pre_order"] is True
    assert campaign.current_orders_count == 2

    # Customer submits direct MoMo transaction ID
    manual_resp = await async_client.post(
        "/api/v1/payments/manual-submit",
        json={
            "order_reference": order_data["reference"],
            "transaction_reference": "MOMO-TXN-998877",
            "sender_phone": "+233501234567",
        },
    )
    assert manual_resp.status_code == 201
    payment_id = manual_resp.json()["id"]

    # Admin verifies manual MoMo -> order moves to PREORDER_HOLD
    with patch(
        "api.services.notification.notification_service.notify_payment_confirmed",
        new_callable=AsyncMock,
    ):
        verify_resp = await async_client.post(
            f"/api/v1/admin/payments/{payment_id}/verify",
            json={"notes": "Confirmed on MTN MoMo statement"},
        )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["payment_status"] == PaymentStatus.PAID.value
    order_obj = e2e_db.orders[uuid.UUID(order_data["id"])]
    assert order_obj.payment_status == PaymentStatus.PAID
    assert order_obj.fulfillment_status == FulfillmentStatus.AWAITING_STOCK


@pytest.mark.asyncio
async def test_e2e_order_cancellation_restores_stock(
    async_client: AsyncClient,
    e2e_db: StatefulTestDB,
) -> None:
    """Cancelling an order via admin restores variant stock and sends cancellation alert."""
    product, variant = _make_instock_product()
    e2e_db.seed_product(product)

    with patch(
        "api.services.notification.notification_service.notify_order_created",
        new_callable=AsyncMock,
    ):
        order_resp = await async_client.post(
            "/api/v1/orders",
            json={
                "customer_name": "Efua Boateng",
                "customer_phone": "+233201234567",
                "delivery_region": "Greater Accra",
                "delivery_address": "Cantonments, Accra",
                "payment_method": PaymentMethod.MOMO_PAYSTACK.value,
                "items": [
                    {
                        "product_id": str(product.id),
                        "variant_id": str(variant.id),
                        "quantity": 2,
                    }
                ],
            },
        )
    assert order_resp.status_code == 201
    assert variant.stock_quantity == 3
    order_id = order_resp.json()["id"]

    with patch(
        "api.services.notification.notification_service.notify_order_cancelled",
        new_callable=AsyncMock,
    ) as mock_cancel_notify:
        cancel_resp = await async_client.patch(
            f"/api/v1/admin/orders/{order_id}/status",
            json={
                "status": FulfillmentStatus.CANCELLED.value,
                "notes": "Customer requested cancellation",
            },
        )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["fulfillment_status"] == FulfillmentStatus.CANCELLED.value
    assert variant.stock_quantity == 5
    mock_cancel_notify.assert_awaited_once()
