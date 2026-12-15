from typing import Annotated

from fastapi import APIRouter, Depends

from api.core.security import get_current_user
from api.models.user import User
from api.schemas.media import UploadSignatureRequest, UploadSignatureResponse
from api.services.media import MediaService

router = APIRouter(prefix="/admin/media", tags=["Admin Media"])


@router.post(
    "/upload-signature",
    response_model=UploadSignatureResponse,
    summary="Generate signed Cloudinary upload payload",
)
async def create_upload_signature(
    payload: UploadSignatureRequest,
    _current_user: Annotated[User, Depends(get_current_user)],
) -> UploadSignatureResponse:
    """Protected admin endpoint returning signed direct-to-Cloudinary upload fields."""
    return MediaService.generate_upload_signature(payload)
