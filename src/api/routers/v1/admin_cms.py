from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.database import get_db_session
from api.core.security import get_current_user
from api.models.user import User
from api.schemas.cms import StorefrontConfigResponse, StorefrontConfigUpdate
from api.services.cms import CMSService

router = APIRouter(prefix="/admin/cms", tags=["Admin CMS"])


@router.patch(
    "/storefront",
    response_model=StorefrontConfigResponse,
    summary="Update storefront CMS and store policy configuration",
)
async def update_storefront_config(
    payload: StorefrontConfigUpdate,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> StorefrontConfigResponse:
    """Protected admin endpoint to update any subset of storefront CMS sections or policies."""
    return await CMSService.update_storefront_config(db, payload, current_user)
