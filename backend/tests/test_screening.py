"""Image validation, extraction cleaning and the full pipeline with a fake extractor."""

import asyncio
import io
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import make_engine, missing_tables
from app.core.errors import AppError
from app.services.extraction_service import clean_extraction
from app.services.image_service import MAX_LONG_SIDE, process_image
from app.services.screening_service import ScreeningService
from tests.conftest import ROOT, FakeExtractor, image_bytes, make_extraction

MB = 1024 * 1024


# --- image validation ---

@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_accepts_supported_formats(fmt: str) -> None:
    out = process_image(image_bytes(fmt), MB)
    assert out.mime_type == "image/jpeg" and out.source_format == fmt


def test_rejects_by_content_not_extension() -> None:
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, format="GIF")
    with pytest.raises(AppError) as exc:
        process_image(buf.getvalue(), MB)
    assert exc.value.status_code == 415


@pytest.mark.parametrize("data", [b"not an image", b"\xff\xd8\xff\xe0" + b"\x00" * 50])
def test_rejects_corrupt(data: bytes) -> None:
    with pytest.raises(AppError) as exc:
        process_image(data, MB)
    assert exc.value.status_code == 422


def test_rejects_truncated_jpeg() -> None:
    data = image_bytes("JPEG", (400, 300))
    with pytest.raises(AppError):
        process_image(data[: len(data) // 2], MB)


def test_rejects_empty_and_oversize() -> None:
    with pytest.raises(AppError) as exc:
        process_image(b"", MB)
    assert exc.value.status_code == 400
    with pytest.raises(AppError) as exc:
        process_image(image_bytes(), 10)
    assert exc.value.status_code == 413


def test_exif_orientation_applied() -> None:
    img = Image.new("RGB", (60, 30))
    exif = img.getexif()
    exif[0x0112] = 6  # rotate 90 degrees
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    out = process_image(buf.getvalue(), MB)
    assert (out.width, out.height) == (30, 60)


def test_downscales_large_but_never_enlarges() -> None:
    big = process_image(image_bytes("PNG", (MAX_LONG_SIDE + 500, 100)), 20 * MB)
    assert big.width == MAX_LONG_SIDE
    small = process_image(image_bytes("PNG", (50, 40)), MB)
    assert (small.width, small.height) == (50, 40)


def test_transparent_png_flattened() -> None:
    buf = io.BytesIO()
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(buf, format="PNG")
    assert process_image(buf.getvalue(), MB).mime_type == "image/jpeg"


# --- extraction cleaning ---

def test_clean_extraction_orders_and_drops_blank() -> None:
    raw = make_extraction("B", "A")
    raw.ingredients[0].position, raw.ingredients[1].position = 5, 2
    raw.ingredients.append(raw.ingredients[0].model_copy(update={"original_name": "  ", "position": 9}))
    clean = clean_extraction(raw)
    assert [(i.original_name, i.position) for i in clean.ingredients] == [("A", 1), ("B", 2)]
    assert clean.status == "success"


def test_clean_extraction_statuses() -> None:
    assert clean_extraction(make_extraction()).status == "no_ingredients_found"
    assert clean_extraction(make_extraction("Aqua", readable=False)).status == "partial"
    assert clean_extraction(make_extraction("Aqua", unreadable_sections=["bottom line"])).status == "partial"
    not_label = clean_extraction(make_extraction("Aqua", is_ingredient_label=False))
    assert not_label.status == "not_an_ingredient_label" and not_label.ingredients == []


def test_section_without_ingredients_is_partial() -> None:
    clean = clean_extraction(make_extraction("Phenoxyethanol", sections_found=["Each 10g contains:", "INGREDIENTS :"]))
    assert clean.status == "partial"
    assert len(clean.unreadable_sections) == 1 and "Each 10g contains:" in clean.unreadable_sections[0]


# --- full pipeline (fake Gemini) ---

def test_pipeline_end_to_end(seeded_session: Session) -> None:
    names = ("Aqua", "Glycerine", "Virana (Vetiveria Zizanioides) Root Extract 10mg", "Phenoxyethanol",
             "Glycerln", "Body & Hand Lotion Base Q.S.", "C.I. 19140")
    fake = FakeExtractor(make_extraction(*names, product_name="Demo Lotion"))
    settings = Settings(_env_file=None, gemini_api_key=None)
    outcome = asyncio.run(ScreeningService(seeded_session, settings, fake).screen(image_bytes(), brand="Demo"))
    resp = outcome.response

    assert fake.calls == 1  # exactly one LLM call per image
    assert resp.product.name == "Demo Lotion" and resp.product.brand == "Demo"
    s = resp.matching_summary
    assert (s.exact_matches, s.alias_matches, s.needs_review, s.unmatched) == (4, 1, 1, 1)
    by_name = {i.original_name: i for i in resp.ingredients}
    assert by_name["Phenoxyethanol"].assessment_status == "known"
    assert by_name["Phenoxyethanol"].assessments[0].source_name.startswith("Regulation (EC) No 1223/2009")
    assert by_name["Aqua"].assessment_status == "insufficient_evidence"
    assert by_name["Glycerln"].assessment_status == "unresolved"
    assert by_name["Glycerln"].candidates[0].canonical_name == "Glycerin"
    assert by_name["Body & Hand Lotion Base Q.S."].canonical_name is None
    assert resp.overall_status == "completed_with_review"
    assert resp.evidence_summary.unresolved_ingredients == ["Glycerln", "Body & Hand Lotion Base Q.S."]
    assert [i.position for i in resp.ingredients] == list(range(1, len(names) + 1))


def test_pipeline_no_gemini_call_for_invalid_image(seeded_session: Session) -> None:
    fake = FakeExtractor(make_extraction("Aqua"))
    with pytest.raises(AppError):
        asyncio.run(ScreeningService(seeded_session, Settings(_env_file=None), fake).screen(b"garbage"))
    assert fake.calls == 0


# --- migrations ---

def test_alembic_migrations_build_schema(tmp_path: Path) -> None:
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    from init_db import upgrade_to_head

    url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    upgrade_to_head(url)
    upgrade_to_head(url)  # idempotent
    engine = make_engine(url)
    assert not missing_tables(engine)
    assert "alembic_version" in inspect(engine).get_table_names()
    engine.dispose()
