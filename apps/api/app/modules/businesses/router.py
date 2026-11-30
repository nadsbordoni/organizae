from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    Path,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.modules.auth.dependencies import (
    get_current_business_id,
    get_current_user,
    get_owned_business_id,
)
from app.modules.businesses.exceptions import (
    BusinessCategoryNotFoundError,
    BusinessConflictError,
    BusinessError,
    BusinessNotFoundError,
    BusinessNotPublishableError,
    InvalidBusinessPaginationError,
    InvalidLogoError,
    LogoTooLargeError,
)
from app.modules.businesses.logo import MAX_LOGO_BYTES
from app.modules.businesses.models import Business
from app.modules.businesses.schemas import (
    BusinessCreate,
    BusinessResponse,
    BusinessUpdate,
    PublicPageResponse,
)
from app.modules.businesses.service import BusinessService
from app.modules.subscriptions.service import SubscriptionService
from app.modules.users.models import User

router = APIRouter(prefix="/businesses", tags=["Businesses"])
# Published business pages, no authentication.
public_router = APIRouter(prefix="/public/pages", tags=["Public pages"])
# The logo, also shown in the panel before the page is published; no authentication.
public_logo_router = APIRouter(prefix="/public/businesses", tags=["Public pages"])


def get_business_service(
    session: Annotated[Session, Depends(get_db)],
) -> BusinessService:
    return BusinessService(
        session,
        SubscriptionService(
            session, trial_days=settings.TRIAL_DAYS, grace_days=settings.GRACE_DAYS
        ),
    )


async def business_error_handler(request: Request, exc: BusinessError) -> JSONResponse:
    status_codes = {
        BusinessNotFoundError: status.HTTP_404_NOT_FOUND,
        BusinessCategoryNotFoundError: status.HTTP_422_UNPROCESSABLE_CONTENT,
        BusinessConflictError: status.HTTP_409_CONFLICT,
        InvalidBusinessPaginationError: status.HTTP_422_UNPROCESSABLE_CONTENT,
        BusinessNotPublishableError: status.HTTP_422_UNPROCESSABLE_CONTENT,
        InvalidLogoError: status.HTTP_422_UNPROCESSABLE_CONTENT,
        LogoTooLargeError: status.HTTP_413_CONTENT_TOO_LARGE,
    }
    status_code = status_codes.get(type(exc), status.HTTP_500_INTERNAL_SERVER_ERROR)
    detail = str(exc) if status_code != 500 else "Internal server error"
    return JSONResponse(status_code=status_code, content={"detail": detail})


@router.post("", response_model=BusinessResponse, status_code=status.HTTP_201_CREATED)
def create_business(
    business_data: BusinessCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[BusinessService, Depends(get_business_service)],
) -> Business:
    return service.create_for_user(business_data, user_id=current_user.id)


@router.get("", response_model=list[BusinessResponse])
def list_businesses(
    business_id: Annotated[UUID, Depends(get_current_business_id)],
    service: Annotated[BusinessService, Depends(get_business_service)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(gt=0, le=100)] = 100,
) -> list[Business]:
    return service.list(business_id=business_id, offset=offset, limit=limit)


@router.get("/{business_id}", response_model=BusinessResponse)
def get_business(
    business_id: Annotated[UUID, Depends(get_owned_business_id)],
    service: Annotated[BusinessService, Depends(get_business_service)],
) -> Business:
    return service.get_by_id(business_id)


@router.patch("/{business_id}", response_model=BusinessResponse)
def update_business(
    business_id: Annotated[UUID, Depends(get_owned_business_id)],
    business_data: BusinessUpdate,
    service: Annotated[BusinessService, Depends(get_business_service)],
) -> Business:
    return service.update(business_id, business_data)


@router.post("/{business_id}/publish", response_model=BusinessResponse)
def publish_business(
    business_id: Annotated[UUID, Depends(get_owned_business_id)],
    service: Annotated[BusinessService, Depends(get_business_service)],
) -> Business:
    return service.publish(business_id)


@public_router.get("/{slug}", response_model=PublicPageResponse)
def get_public_page(
    slug: Annotated[str, Path(max_length=80, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")],
    service: Annotated[BusinessService, Depends(get_business_service)],
) -> PublicPageResponse:
    return service.get_public_page(slug)


@router.delete("/{business_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_business(
    business_id: Annotated[UUID, Depends(get_owned_business_id)],
    service: Annotated[BusinessService, Depends(get_business_service)],
) -> Response:
    service.delete(business_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/{business_id}/logo", response_model=BusinessResponse)
async def upload_business_logo(
    business_id: Annotated[UUID, Depends(get_owned_business_id)],
    file: UploadFile,
    service: Annotated[BusinessService, Depends(get_business_service)],
) -> Business:
    # One byte past the limit is enough to know the file is too big.
    data = await file.read(MAX_LOGO_BYTES + 1)
    return service.set_logo(business_id, data)


@router.delete("/{business_id}/logo", status_code=status.HTTP_204_NO_CONTENT)
def delete_business_logo(
    business_id: Annotated[UUID, Depends(get_owned_business_id)],
    service: Annotated[BusinessService, Depends(get_business_service)],
) -> Response:
    service.remove_logo(business_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@public_logo_router.get(
    "/{business_id}/logo",
    response_class=Response,
    responses={200: {"content": {"image/webp": {}}}},
)
def get_business_logo(
    business_id: UUID,
    service: Annotated[BusinessService, Depends(get_business_service)],
) -> Response:
    # The URL changes with each upload (?v=), so the image can be cached for a long time.
    return Response(
        content=service.get_logo(business_id),
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=604800"},
    )
