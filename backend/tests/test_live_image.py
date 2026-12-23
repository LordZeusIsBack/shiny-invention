"""Live integration test: real image + real Gemini + seeded temp DB. Never runs by default.

    pytest -m live --run-live -s
Optional: LABEL_IMAGE=path\\to\\image.jpg (default: first image in test_images/).
"""

import asyncio
import os
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services.debug_report import format_report
from app.services.gemini_service import GeminiService
from app.services.screening_service import ScreeningService
from tests.conftest import ROOT


def _image() -> Path | None:
    if env := os.environ.get("LABEL_IMAGE"):
        return Path(env)
    found = sorted(p for p in (ROOT / "test_images").glob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})
    return found[0] if found else None


@pytest.mark.live
def test_real_image_pipeline(seeded_session: Session) -> None:
    settings = get_settings()
    if settings.gemini_api_key is None:
        pytest.fail("GEMINI_API_KEY is not set in .env")
    image = _image()
    if image is None or not image.is_file():
        pytest.fail("No image found. Put one in test_images/ or set LABEL_IMAGE.")

    outcome = asyncio.run(ScreeningService(seeded_session, settings, GeminiService(settings)).screen(image.read_bytes()))
    print(f"\nImage: {image.name}")
    print(format_report(outcome))

    r = outcome.response
    assert outcome.gemini.extraction.is_ingredient_label
    assert r.extraction.total_extracted > 0
    assert r.matching_summary.exact_matches + r.matching_summary.alias_matches > 0
    # Precision invariant: nothing without a confirmed canonical ingredient carries assessments.
    for ing in r.ingredients:
        if ing.review_status != "matched":
            assert ing.ingredient_id is None and ing.assessments == []
