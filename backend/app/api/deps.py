from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.services.gemini_service import ExtractionClient, GeminiService

DbSession = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]


@lru_cache
def get_extractor() -> ExtractionClient:
    """One shared Gemini client per process. Tests override this dependency with a fake."""
    return GeminiService(get_settings())


Extractor = Annotated[ExtractionClient, Depends(get_extractor)]
