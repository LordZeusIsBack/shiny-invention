from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile

from app.api.deps import AppSettings, DbSession, Extractor
from app.core.errors import AppError, ErrorResponse
from app.schemas.screening import ScreeningResponse
from app.services.screening_service import ScreeningService

router = APIRouter(tags=["screening"])

_ERRORS = {
    400: {"model": ErrorResponse, "description": "Empty upload"},
    413: {"model": ErrorResponse, "description": "Image too large"},
    415: {"model": ErrorResponse, "description": "Unsupported image type"},
    422: {"model": ErrorResponse, "description": "Corrupted image or invalid form fields"},
    502: {"model": ErrorResponse, "description": "Gemini rejected the request or returned invalid output"},
    503: {"model": ErrorResponse, "description": "Gemini not configured, rate-limited or unavailable"},
    504: {"model": ErrorResponse, "description": "Gemini timed out"},
}


@router.post("/screen", response_model=ScreeningResponse, responses=_ERRORS)
async def screen_label(
    db: DbSession,
    settings: AppSettings,
    extractor: Extractor,
    file: Annotated[UploadFile, File(description="Photo of the ingredient label (JPEG, PNG or WEBP).")],
    product_name: Annotated[str | None, Form(max_length=255)] = None,
    brand: Annotated[str | None, Form(max_length=255)] = None,
) -> ScreeningResponse:
    # Read at most limit+1 bytes so an oversized upload is rejected without loading all of it.
    raw = await file.read(settings.max_image_size_bytes + 1)
    if len(raw) > settings.max_image_size_bytes:
        raise AppError(413, "invalid_image", f"Image exceeds the {settings.max_image_size_mb:g} MB upload limit.")
    outcome = await ScreeningService(db, settings, extractor).screen(
        raw, (product_name or "").strip() or None, (brand or "").strip() or None
    )
    return outcome.response
