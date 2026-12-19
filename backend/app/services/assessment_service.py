"""Deterministic assessment lookup from SQLite. No LLM involvement."""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Ingredient
from app.schemas.assessment import AssessmentOut, SourceRef


@dataclass
class IngredientAssessmentView:
    ingredient_id: int
    canonical_name: str
    category: str
    description: str | None
    # known | insufficient_evidence | needs_review (never inferred from category or absence of data)
    assessment_status: str
    assessments: list[AssessmentOut] = field(default_factory=list)
    sources: list[SourceRef] = field(default_factory=list)


def get_assessments(session: Session, ingredient_ids: set[int]) -> dict[int, IngredientAssessmentView]:
    if not ingredient_ids:
        return {}
    rows = session.scalars(
        select(Ingredient).where(Ingredient.id.in_(ingredient_ids)).options(selectinload(Ingredient.assessments))
    )
    views: dict[int, IngredientAssessmentView] = {}
    for ingredient in rows:
        assessments = [AssessmentOut.model_validate(a) for a in
                       sorted(ingredient.assessments, key=lambda a: (a.assessment_type, a.jurisdiction))]
        status = ingredient.assessment_status
        if not assessments and status == "known":
            status = "insufficient_evidence"  # a "known" flag without records is not evidence
        if assessments and status == "insufficient_evidence":
            status = "known"
        sources = list({(a.source_name, a.source_url): SourceRef(name=a.source_name, url=a.source_url)
                        for a in assessments}.values())
        views[ingredient.id] = IngredientAssessmentView(
            ingredient_id=ingredient.id,
            canonical_name=ingredient.inci_name,
            category=ingredient.category,
            description=ingredient.description,
            assessment_status=status,
            assessments=assessments,
            sources=sources,
        )
    return views
