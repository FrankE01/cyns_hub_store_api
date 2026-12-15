from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class AnnouncementConfig(BaseModel):
    """Top storefront announcement bar configuration."""

    enabled: bool = True
    text: str = Field(..., max_length=300)
    link_text: str = Field(default="", max_length=80)
    link_href: str = Field(default="/shop", max_length=255)


class HeroConfig(BaseModel):
    """Homepage hero banner configuration."""

    headline: str = Field(..., max_length=300)
    subheadline: str = Field(default="", max_length=500)
    background_image: str = Field(default="", max_length=500)
    cta_text: str = Field(default="Explore Collection", max_length=80)
    cta_link: str = Field(default="/shop", max_length=255)
    show_logo: bool = True


class CuratedCollectionItem(BaseModel):
    """Curated collection card displayed on the storefront homepage."""

    id: str = Field(..., min_length=1, max_length=64)
    tag: str = Field(default="", max_length=80)
    title: str = Field(..., min_length=1, max_length=120)
    link_text: str = Field(default="Shop Now", max_length=80)
    link_href: str = Field(..., max_length=255)
    image: str = Field(default="", max_length=500)


class StorePoliciesConfig(BaseModel):
    """Delivery pricing and direct Mobile Money / WhatsApp store policies."""

    free_delivery_threshold: Decimal = Field(
        default=Decimal("600.00"),
        ge=Decimal("0.00"),
        description="Subtotal threshold in GHS above which delivery is free",
    )
    accra_delivery_fee: Decimal = Field(
        default=Decimal("35.00"),
        ge=Decimal("0.00"),
        description="Standard Greater Accra delivery fee in GHS",
    )
    outside_accra_delivery_fee: Decimal = Field(
        default=Decimal("65.00"),
        ge=Decimal("0.00"),
        description="Standard delivery fee outside Greater Accra in GHS",
    )
    whatsapp_number: str = Field(default="233240000000", max_length=30)
    momo_number: str = Field(default="024 123 4567", max_length=40)
    momo_account_name: str = Field(
        default="CYNTHIA E. / CYN'S HUB",
        max_length=120,
    )


class StorefrontConfigResponse(BaseModel):
    """Full storefront CMS and store policy configuration."""

    announcement: AnnouncementConfig
    hero: HeroConfig
    curated_collections: list[CuratedCollectionItem] = Field(default_factory=list)
    policies: StorePoliciesConfig
    updated_at: datetime | None = None


class StorefrontConfigUpdate(BaseModel):
    """Partial update payload for storefront CMS and store policies."""

    announcement: AnnouncementConfig | None = None
    hero: HeroConfig | None = None
    curated_collections: list[CuratedCollectionItem] | None = None
    policies: StorePoliciesConfig | None = None
