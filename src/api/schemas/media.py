import enum
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

ALLOWED_IMAGE_CONTENT_TYPES: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}


class MediaFolder(enum.StrEnum):
    """Permitted storefront asset folders."""

    PRODUCTS = "products"
    CATEGORIES = "categories"
    CMS = "cms"


class UploadSignatureRequest(BaseModel):
    """Request payload for generating a signed Cloudinary upload."""

    folder: MediaFolder
    content_type: str = Field(
        ...,
        description="MIME type of the image (image/jpeg, image/png, image/webp)",
    )
    file_size: int = Field(
        ...,
        gt=0,
        description="File size in bytes",
    )

    @field_validator("content_type")
    @classmethod
    def validate_content_type(cls, value: str) -> str:
        normalized = value.lower().strip()
        if normalized not in ALLOWED_IMAGE_CONTENT_TYPES:
            allowed = ", ".join(sorted(ALLOWED_IMAGE_CONTENT_TYPES))
            raise ValueError(
                f"Unsupported content_type '{value}'. Allowed types: {allowed}."
            )
        return normalized


class UploadSignatureResponse(BaseModel):
    """Signed direct-to-Cloudinary upload parameters returned to admin clients."""

    provider: str = "cloudinary"
    upload_url: str
    method: str = "POST"
    fields: dict[str, str]
    public_id: str
    public_url: str
    expires_at: datetime
