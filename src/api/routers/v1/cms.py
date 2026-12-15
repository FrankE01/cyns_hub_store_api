from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.database import get_db_session
from api.schemas.cms import StorefrontConfigResponse
from api.services.cms import CMSService

router = APIRouter(prefix="/storefront", tags=["Storefront CMS"])


@router.get(
    "/config",
    response_model=StorefrontConfigResponse,
    summary="Get storefront CMS and store policy configuration",
)
async def get_storefront_config(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> StorefrontConfigResponse:
    """Public endpoint returning announcement bar, hero, curated collections, and store policies."""
    return await CMSService.get_storefront_config(db)
