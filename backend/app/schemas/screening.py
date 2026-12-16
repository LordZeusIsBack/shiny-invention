from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel

from app.schemas.assessment import AssessmentOut, SourceRef

DISCLAIMER = (
    "Informational screening only. This result is not a medical diagnosis, a personalised dermatological "
    "recommendation or a guarantee of product safety. Missing assessment data means the evidence was not "
    "available in this database, not that an ingredient is safe or unsafe."
)

# SQLite stores UTC without an offset. Attach it, or browsers read the value as local time.
UtcDatetime = Annotated[datetime, AfterValidator(lambda v: v.replace(tzinfo=UTC) if v.tzinfo is None else v)]


class ProductInfo(BaseModel):
    name: str | None
    brand: str | None


class ExtractionInfo(BaseModel):
    status: str  # success | partial | no_ingredients_found | not_an_ingredient_label
    total_extracted: int
    unreadable_sections: list[str]
    notes: str | None
    model: str | None


class MatchingSummary(BaseModel):
    exact_matches: int = 0
    alias_matches: int = 0
    fuzzy_matches: int = 0
    needs_review: int = 0
    unmatched: int = 0


class CandidateOut(BaseModel):
    ingredient_id: int
    canonical_name: str
    matched_name: str
    matched_via: str
    score: float


class ScreenedIngredient(BaseModel):
    position: int
    original_name: str
    normalized_name: str
    extraction_confidence: float | None
    is_readable: bool
    ingredient_id: int | None
    canonical_name: str | None
    category: str | None
    description: str | None
    match_method: str
    match_confidence: float
    review_status: str
    match_note: str | None
    candidates: list[CandidateOut]
    # known | insufficient_evidence | needs_review | unresolved (no confirmed canonical ingredient)
    assessment_status: str
    assessments: list[AssessmentOut]
    sources: list[SourceRef]


class EvidenceSummary(BaseModel):
    """Transparent counts, not a safety score."""

    total_ingredients: int
    resolved: int
    with_assessments: int
    insufficient_evidence: int
    unresolved: int
    unresolved_ingredients: list[str]
    limitations: list[str]


class ScreeningResponse(BaseModel):
    screening_id: int
    created_at: UtcDatetime
    product: ProductInfo
    extraction: ExtractionInfo
    matching_summary: MatchingSummary
    ingredients: list[ScreenedIngredient]
    evidence_summary: EvidenceSummary
    overall_status: str  # completed | completed_with_review | no_ingredients_found
    disclaimer: str = DISCLAIMER


class ScreeningListItem(BaseModel):
    id: int
    product_name: str | None
    brand: str | None
    extraction_status: str
    total_ingredients: int
    matched_ingredients: int
    unmatched_ingredients: int
    created_at: UtcDatetime


class ScreeningListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ScreeningListItem]
