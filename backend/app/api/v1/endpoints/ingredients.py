import secrets
from typing import Annotated

from fastapi import APIRouter, Header, Query
from starlette.concurrency import run_in_threadpool

from app.api.deps import AppSettings, DbSession
from app.core.errors import AppError, ErrorResponse
from app.repositories.ingredient_repository import get_ingredient, search_ingredients
from app.schemas.dataset import Category, DatasetPayload, ImportReport
from app.schemas.ingredient import IngredientDetail, IngredientSearchResponse, IngredientSummary
from app.services.import_service import import_dataset

router = APIRouter(prefix="/ingredients", tags=["ingredients"])


@router.get("/search", response_model=IngredientSearchResponse)
def search(
    db: DbSession,
    name: Annotated[str | None, Query(max_length=255, description="Matches INCI name, common name or alias")] = None,
    category: Category | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> IngredientSearchResponse:
    total, items = search_ingredients(db, name, category, limit, offset)
    return IngredientSearchResponse(
        total=total, limit=limit, offset=offset,
        items=[IngredientSummary.model_validate(i) for i in items],
    )


@router.get(
    "/{ingredient_id}",
    response_model=IngredientDetail,
    responses={404: {"model": ErrorResponse, "description": "Not found"}},
)
def ingredient_detail(ingredient_id: int, db: DbSession) -> IngredientDetail:
    ingredient = get_ingredient(db, ingredient_id)
    if ingredient is None:
        raise AppError(404, "not_found", f"Ingredient {ingredient_id} not found.")
    return IngredientDetail.model_validate(ingredient)


@router.post(
    "/import",
    response_model=ImportReport,
    responses={403: {"model": ErrorResponse, "description": "Missing or wrong X-Admin-Key, or import disabled"}},
)
async def import_ingredients(
    payload: DatasetPayload,
    db: DbSession,
    settings: AppSettings,
    x_admin_key: Annotated[str | None, Header()] = None,
) -> ImportReport:
    """Administrative import of curated data. Disabled unless ADMIN_API_KEY is set."""
    expected = settings.admin_api_key
    if expected is None:
        raise AppError(403, "import_disabled", "Import is disabled. Set ADMIN_API_KEY to enable it.")
    if not x_admin_key or not secrets.compare_digest(x_admin_key, expected.get_secret_value()):
        raise AppError(403, "forbidden", "Invalid or missing X-Admin-Key header.")
    return await run_in_threadpool(import_dataset, db, payload)
