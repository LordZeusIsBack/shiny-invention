import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Ingredient, IngredientAlias, IngredientAssessment
from app.schemas.dataset import DatasetPayload
from app.services.assessment_service import get_assessments
from app.services.import_service import import_dataset, load_data_dir
from tests.conftest import ROOT


def _id(session: Session, inci: str) -> int:
    return session.scalar(select(Ingredient.id).where(Ingredient.inci_name == inci))  # type: ignore[return-value]


def test_assessment_retrieved(seeded_session: Session) -> None:
    pid = _id(seeded_session, "Phenoxyethanol")
    view = get_assessments(seeded_session, {pid})[pid]
    assert view.assessment_status == "known"
    assert view.assessments[0].jurisdiction == "EU"
    assert view.assessments[0].conditions == {"max_concentration_percent": 1.0, "product_types": "all"}
    assert view.sources and view.sources[0].url


def test_missing_assessment_is_insufficient_evidence(seeded_session: Session) -> None:
    gid = _id(seeded_session, "Glycerin")
    view = get_assessments(seeded_session, {gid})[gid]
    assert view.assessment_status == "insufficient_evidence"
    assert view.assessments == [] and view.sources == []


def test_assessment_types_kept_separate(seeded_session: Session) -> None:
    bid = _id(seeded_session, "Benzyl Alcohol")
    seeded_session.add(IngredientAssessment(
        ingredient_id=bid, assessment_type="labelling_requirement", assessment_value="demo",
        assessment_summary="Demo record for testing.", evidence_level="demo", jurisdiction="EU",
        source_name="Demo source", verification_status="demo"))
    seeded_session.commit()
    types = {a.assessment_type for a in get_assessments(seeded_session, {bid})[bid].assessments}
    assert types == {"regulatory_status", "labelling_requirement"}


# --- dataset integrity ---

def test_seed_counts_and_minimum_size(seeded_session: Session) -> None:
    count = seeded_session.scalar(select(func.count(Ingredient.id)))
    assert count is not None and count >= 100
    categories = set(seeded_session.scalars(select(Ingredient.category).distinct()))
    assert {"humectant", "emollient", "occlusive", "surfactant", "preservative", "antioxidant", "exfoliant",
            "emulsifier", "thickener", "fragrance", "uv_filter", "skin_conditioning", "botanical_extract",
            "ph_adjuster"} <= categories


def test_every_assessment_has_provenance(seeded_session: Session) -> None:
    for a in seeded_session.scalars(select(IngredientAssessment)):
        assert a.source_name and a.source_url and a.evidence_level and a.verification_status


def test_seed_is_repeatable(seeded_session: Session) -> None:
    report = import_dataset(seeded_session, load_data_dir(ROOT / "data"))
    assert (report.ingredients.inserted, report.aliases.inserted, report.assessments.inserted) == (0, 0, 0)
    assert report.ingredients.updated == 0 and not report.errors


def test_import_reports_invalid_and_updates(seeded_session: Session) -> None:
    payload = DatasetPayload(
        ingredients=[
            {"inci_name": "Glycerin", "category": "humectant", "description": "Updated description."},
            {"inci_name": "", "category": "humectant"},
            {"inci_name": "Bad Category", "category": "miracle"},
        ],
        aliases=[
            {"alias": "Glycerol", "inci_name": "Aqua", "source": "conflict"},  # already points to Glycerin
            {"alias": "Something", "inci_name": "Not In DB", "source": "x"},
        ],
        assessments=[{"inci_name": "Glycerin", "assessment_type": "irritation", "assessment_value": "x",
                      "assessment_summary": "x", "evidence_level": "demo"}],  # no source_name
    )
    report = import_dataset(seeded_session, payload)
    assert report.ingredients.updated == 1 and report.ingredients.invalid == 2
    assert report.aliases.invalid == 2
    assert report.assessments.invalid == 1
    assert len(report.errors) == 5


def test_import_does_not_touch_screenings(client, seeded_session: Session) -> None:  # type: ignore[no-untyped-def]
    from tests.conftest import image_bytes

    client.post("/api/v1/screen", files={"file": ("l.jpg", image_bytes(), "image/jpeg")})
    import_dataset(seeded_session, load_data_dir(ROOT / "data"))
    assert client.get("/api/v1/screenings").json()["total"] == 1


# --- database constraints ---

def test_foreign_keys_enforced(seeded_session: Session) -> None:
    seeded_session.add(IngredientAlias(ingredient_id=999_999, alias="x", normalized_alias="x-orphan", source="t"))
    with pytest.raises(IntegrityError):
        seeded_session.commit()


def test_duplicate_normalized_alias_rejected(seeded_session: Session) -> None:
    seeded_session.add(IngredientAlias(ingredient_id=_id(seeded_session, "Glycerin"), alias="WATER",
                                       normalized_alias="water", source="t"))
    with pytest.raises(IntegrityError):
        seeded_session.commit()


def test_duplicate_inci_rejected(seeded_session: Session) -> None:
    seeded_session.add(Ingredient(inci_name="Aqua", normalized_name="aqua-2", category="solvent"))
    with pytest.raises(IntegrityError):
        seeded_session.commit()


def test_invalid_assessment_status_rejected(seeded_session: Session) -> None:
    seeded_session.add(Ingredient(inci_name="Zz", normalized_name="zz", category="other", assessment_status="safe"))
    with pytest.raises(IntegrityError):
        seeded_session.commit()
