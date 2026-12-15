import hashlib
import time
import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, status

from api.core.config import settings
from api.schemas.media import (
    ALLOWED_IMAGE_CONTENT_TYPES,
    UploadSignatureRequest,
    UploadSignatureResponse,
)

# Cloudinary signed upload timestamps are valid for 1 hour.
CLOUDINARY_SIGNATURE_TTL_SECONDS = 3600


class MediaService:
    """Generates short-lived signed upload payloads for Cloudinary."""

    @staticmethod
    def sign_cloudinary_params(params: dict[str, str], api_secret: str) -> str:
        """Computes Cloudinary SHA-1 signature over alphabetically sorted params."""
        serialized = "&".join(
            f"{key}={params[key]}" for key in sorted(params) if params[key] != ""
        )
        return hashlib.sha1(f"{serialized}{api_secret}".encode()).hexdigest()

    @staticmethod
    def generate_upload_signature(
        payload: UploadSignatureRequest,
    ) -> UploadSignatureResponse:
        """Validates file constraints and returns a signed Cloudinary upload payload."""
        max_bytes = settings.media.max_file_size_bytes
        if payload.file_size > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"File size ({payload.file_size} bytes) exceeds maximum allowed "
                    f"limit of {max_bytes} bytes."
                ),
            )

        cloud_name = settings.media.cloudinary_cloud_name
        api_key = settings.media.cloudinary_api_key
        api_secret = settings.media.cloudinary_api_secret

        folder_path = f"cynshub/{payload.folder.value}"
        asset_id = uuid.uuid4().hex
        timestamp = int(time.time())

        params_to_sign = {
            "folder": folder_path,
            "public_id": asset_id,
            "timestamp": str(timestamp),
        }
        signature = MediaService.sign_cloudinary_params(params_to_sign, api_secret)

        ext = ALLOWED_IMAGE_CONTENT_TYPES[payload.content_type]
        full_public_id = f"{folder_path}/{asset_id}"
        upload_url = f"https://api.cloudinary.com/v1_1/{cloud_name}/image/upload"
        public_url = (
            f"https://res.cloudinary.com/{cloud_name}/image/upload/"
            f"{full_public_id}.{ext}"
        )

        return UploadSignatureResponse(
            provider=settings.media.provider,
            upload_url=upload_url,
            method="POST",
            fields={
                "api_key": api_key,
                "folder": folder_path,
                "public_id": asset_id,
                "timestamp": str(timestamp),
                "signature": signature,
            },
            public_id=full_public_id,
            public_url=public_url,
            expires_at=datetime.fromtimestamp(
                timestamp + CLOUDINARY_SIGNATURE_TTL_SECONDS,
                tz=UTC,
            ),
        )
