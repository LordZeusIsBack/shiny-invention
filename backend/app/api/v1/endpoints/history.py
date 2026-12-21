from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DbSession
from app.core.errors import AppError, ErrorResponse
from app.repositories.screening_repository import get_screening, list_screenings
from app.schemas.screening import ScreeningListItem, ScreeningListResponse, ScreeningResponse
from app.services.screening_service import build_response

router = APIRouter(prefix="/screenings", tags=["history"])


@router.get("", response_model=ScreeningListResponse)
def recent_screenings(
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ScreeningListResponse:
    total, items = list_screenings(db, limit, offset)
    return ScreeningListResponse(
        total=total, limit=limit, offset=offset,
        items=[ScreeningListItem.model_validate(s, from_attributes=True) for s in items],
    )


@router.get(
    "/{screening_id}",
    response_model=ScreeningResponse,
    responses={404: {"model": ErrorResponse, "description": "Not found"}},
)
def screening_detail(screening_id: int, db: DbSession) -> ScreeningResponse:
    """Stored match results; assessments reflect the current database, not a snapshot."""
    screening = get_screening(db, screening_id)
    if screening is None:
        raise AppError(404, "not_found", f"Screening {screening_id} not found.")
    return build_response(db, screening)
