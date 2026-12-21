"""FastAPI application entry point:  uvicorn app.main:app --reload"""

import logging
from collections.abc import Mapping

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, select, text
from starlette.exceptions import HTTPException

from app.api.deps import AppSettings, DbSession, Extractor
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.database import missing_tables
from app.core.errors import AppError, ErrorResponse
from app.core.logging import configure_logging
from app.models import Ingredient

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Gemini reads the label; SQLite and deterministic matching identify and assess ingredients.",
)
if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
app.include_router(api_router, responses={422: {"model": ErrorResponse, "description": "Invalid request"}})


def _error(status: int, code: str, message: str, headers: Mapping[str, str] | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}}, headers=headers)


@app.exception_handler(AppError)
async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    return _error(exc.status_code, exc.code, exc.message)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    # loc is e.g. ("body", "file") or ("query", "limit"). The rejected input is never echoed back.
    problems = [f"{'.'.join(str(p) for p in e['loc'][1:]) or 'request'}: {e['msg']}" for e in exc.errors()]
    return _error(422, "validation_error", "; ".join(problems))


@app.exception_handler(HTTPException)
async def http_error_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    """Framework errors such as an unknown path (404) or a wrong method (405)."""
    code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
    return _error(exc.status_code, code, str(exc.detail), exc.headers)


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error path=%s", request.url.path)
    return _error(500, "internal_error", "Internal server error.")


class RootInfo(BaseModel):
    name: str
    version: str
    status: str
    docs: str


class HealthInfo(BaseModel):
    status: str  # ok | degraded
    database_connected: bool
    database_initialised: bool
    ingredient_count: int
    gemini_configured: bool
    gemini_model: str


@app.get("/", response_model=RootInfo, tags=["meta"])
def root(cfg: AppSettings) -> RootInfo:
    return RootInfo(name=cfg.app_name, version=cfg.app_version, status="ok", docs="/docs")


@app.get("/health", response_model=HealthInfo, tags=["meta"])
def health(db: DbSession, cfg: AppSettings, extractor: Extractor) -> HealthInfo:
    connected = initialised = False
    count = 0
    try:
        db.execute(text("SELECT 1"))
        connected = True
        initialised = not missing_tables(db.get_bind())  # type: ignore[arg-type]
        if initialised:
            count = db.scalar(select(func.count(Ingredient.id))) or 0
    except Exception:
        logger.exception("health check database error")
    configured = bool(getattr(extractor, "configured", True))
    ok = connected and initialised and count > 0 and configured
    return HealthInfo(
        status="ok" if ok else "degraded",
        database_connected=connected,
        database_initialised=initialised,
        ingredient_count=count,
        gemini_configured=configured,
        gemini_model=cfg.gemini_model,
    )
