import hashlib
import uuid

import pytest
from httpx2 import AsyncClient

from api.core.config import settings
from api.core.security import get_current_user
from api.main import app
from api.models.user import User, UserRole
from api.services.media import MediaService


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


def test_sign_cloudinary_params_matches_sha1_spec() -> None:
    """Verify Cloudinary signature sorts params alphabetically and appends api_secret."""
    params = {
        "timestamp": "1700000000",
        "folder": "cynshub/products",
        "public_id": "abc123",
    }
    secret = "test_secret"
    expected = hashlib.sha1(
        b"folder=cynshub/products&public_id=abc123&timestamp=1700000000test_secret"
    ).hexdigest()
    assert MediaService.sign_cloudinary_params(params, secret) == expected


@pytest.mark.asyncio
async def test_upload_signature_requires_auth(async_client: AsyncClient) -> None:
    """POST /api/v1/admin/media/upload-signature rejects unauthenticated requests."""
    response = await async_client.post(
        "/api/v1/admin/media/upload-signature",
        json={
            "folder": "products",
            "content_type": "image/jpeg",
            "file_size": 1024,
        },
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_upload_signature_generates_valid_cloudinary_payload(
    async_client: AsyncClient,
    admin_user: User,
) -> None:
    """Authenticated admin receives valid signed Cloudinary upload fields and CDN URL."""
    app.dependency_overrides[get_current_user] = lambda: admin_user
    try:
        response = await async_client.post(
            "/api/v1/admin/media/upload-signature",
            json={
                "folder": "products",
                "content_type": "image/webp",
                "file_size": 512_000,
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["provider"] == "cloudinary"
        assert data["method"] == "POST"
        assert data["upload_url"].endswith(
            f"/v1_1/{settings.media.cloudinary_cloud_name}/image/upload"
        )
        assert data["public_id"].startswith("cynshub/products/")
        assert data["public_url"].endswith(".webp")

        fields = data["fields"]
        assert fields["api_key"] == settings.media.cloudinary_api_key
        assert fields["folder"] == "cynshub/products"
        expected_sig = MediaService.sign_cloudinary_params(
            {
                "folder": fields["folder"],
                "public_id": fields["public_id"],
                "timestamp": fields["timestamp"],
            },
            settings.media.cloudinary_api_secret,
        )
        assert fields["signature"] == expected_sig
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_upload_signature_rejects_unsupported_content_type(
    async_client: AsyncClient,
    admin_user: User,
) -> None:
    """Non-image MIME types are rejected with 422."""
    app.dependency_overrides[get_current_user] = lambda: admin_user
    try:
        response = await async_client.post(
            "/api/v1/admin/media/upload-signature",
            json={
                "folder": "cms",
                "content_type": "application/pdf",
                "file_size": 1024,
            },
        )
        assert response.status_code == 422
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_upload_signature_rejects_oversized_file(
    async_client: AsyncClient,
    admin_user: User,
) -> None:
    """Files exceeding MEDIA_MAX_FILE_SIZE_BYTES (5 MB default) are rejected with 422."""
    app.dependency_overrides[get_current_user] = lambda: admin_user
    try:
        response = await async_client.post(
            "/api/v1/admin/media/upload-signature",
            json={
                "folder": "categories",
                "content_type": "image/png",
                "file_size": settings.media.max_file_size_bytes + 1,
            },
        )
        assert response.status_code == 422
    finally:
        app.dependency_overrides.pop(get_current_user, None)
