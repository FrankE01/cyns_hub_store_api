from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.cms import StoreSetting
from api.models.user import User
from api.schemas.cms import (
    AnnouncementConfig,
    CuratedCollectionItem,
    HeroConfig,
    StorefrontConfigResponse,
    StorefrontConfigUpdate,
    StorePoliciesConfig,
)

STOREFRONT_SETTING_KEY = "storefront"


def _default_storefront_config() -> StorefrontConfigResponse:
    """Returns default storefront CMS and policy settings aligned with apps/web."""
    return StorefrontConfigResponse(
        announcement=AnnouncementConfig(
            enabled=True,
            text=(
                "Pre-orders open for the Festive Drop — Free delivery in "
                "Greater Accra on orders over GH₵ 600"
            ),
            link_text="Shop Now",
            link_href="/shop",
        ),
        hero=HeroConfig(
            headline=(
                "Effortless, elevated female silhouettes tailored for sunlit "
                "days and timeless grace."
            ),
            subheadline=(
                "Curated drops and limited pre-order collections handcrafted "
                "for the modern African woman."
            ),
            background_image="",
            cta_text="Explore Collection",
            cta_link="/shop",
            show_logo=True,
        ),
        curated_collections=[
            CuratedCollectionItem(
                id="cur-1",
                tag="SUNNY DAYS AHEAD",
                title="Summer Essentials",
                link_text="Shop The Collection",
                link_href="/shop/dresses",
                image="",
            ),
            CuratedCollectionItem(
                id="cur-2",
                tag="FINISHING TOUCHES",
                title="Accessorize",
                link_text="Discover Pieces",
                link_href="/shop/accessories",
                image="",
            ),
        ],
        policies=StorePoliciesConfig(
            free_delivery_threshold=Decimal("600.00"),
            accra_delivery_fee=Decimal("35.00"),
            outside_accra_delivery_fee=Decimal("65.00"),
            whatsapp_number="233240000000",
            momo_number="024 123 4567",
            momo_account_name="CYNTHIA E. / CYN'S HUB",
        ),
        updated_at=None,
    )


class CMSService:
    """Service layer for storefront CMS sections and store policies."""

    @staticmethod
    async def get_storefront_config(db: AsyncSession) -> StorefrontConfigResponse:
        """Loads persisted storefront configuration, falling back to defaults."""
        defaults = _default_storefront_config()
        stmt = select(StoreSetting).where(StoreSetting.key == STOREFRONT_SETTING_KEY)
        result = await db.execute(stmt)
        setting = result.scalar_one_or_none()

        if not isinstance(setting, StoreSetting) or not isinstance(setting.value, dict):
            return defaults

        merged: dict[str, Any] = defaults.model_dump(
            mode="json", exclude={"updated_at"}
        )
        for section in ("announcement", "hero", "curated_collections", "policies"):
            if section in setting.value and setting.value[section] is not None:
                merged[section] = setting.value[section]

        return StorefrontConfigResponse(
            **merged,
            updated_at=setting.updated_at,
        )

    @staticmethod
    async def update_storefront_config(
        db: AsyncSession,
        payload: StorefrontConfigUpdate,
        admin_user: User,
    ) -> StorefrontConfigResponse:
        """Merges partial storefront CMS updates and persists them."""
        current = await CMSService.get_storefront_config(db)
        data = current.model_dump(mode="json", exclude={"updated_at"})

        updates = payload.model_dump(mode="json", exclude_unset=True)
        for section, value in updates.items():
            if value is not None:
                data[section] = value

        # Validate the merged payload before persisting
        validated = StorefrontConfigResponse(**data, updated_at=current.updated_at)
        serialized = validated.model_dump(mode="json", exclude={"updated_at"})

        stmt = select(StoreSetting).where(StoreSetting.key == STOREFRONT_SETTING_KEY)
        result = await db.execute(stmt)
        setting = result.scalar_one_or_none()

        if isinstance(setting, StoreSetting):
            setting.value = serialized
            setting.updated_by = admin_user.id
        else:
            setting = StoreSetting(
                key=STOREFRONT_SETTING_KEY,
                value=serialized,
                updated_by=admin_user.id,
            )
            db.add(setting)

        await db.flush()
        await db.refresh(setting)

        return StorefrontConfigResponse(
            **serialized,
            updated_at=setting.updated_at,
        )
