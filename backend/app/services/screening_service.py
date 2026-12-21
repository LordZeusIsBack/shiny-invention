"""Orchestrates the screening pipeline: image -> Gemini -> clean -> match -> assess -> store -> response."""

import logging
from dataclasses import dataclass, field

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.models import Screening, ScreeningIngredient
from app.repositories.screening_repository import save_screening
from app.schemas.screening import (
    CandidateOut,
    EvidenceSummary,
    ExtractionInfo,
    MatchingSummary,
    ProductInfo,
    ScreenedIngredient,
    ScreeningResponse,
)
from app.services.assessment_service import get_assessments
from app.services.extraction_service import CleanExtraction, clean_extraction
from app.services.gemini_service import ExtractionClient, GeminiResult
from app.services.image_service import ProcessedImage, process_image
from app.services.matching_service import MatchingService, MatchResult, get_index

logger = logging.getLogger(__name__)


@dataclass
class ScreeningOutcome:
    """The API response plus intermediate artefacts for the debug report."""

    response: ScreeningResponse
    image: ProcessedImage
    gemini: GeminiResult
    extraction: CleanExtraction
    matches: list[MatchResult] = field(default_factory=list)


def build_response(session: Session, screening: Screening) -> ScreeningResponse:
    rows = screening.ingredients
    views = get_assessments(session, {r.ingredient_id for r in rows if r.ingredient_id is not None})

    summary = MatchingSummary()
    items: list[ScreenedIngredient] = []
    for row in rows:
        if row.review_status == "matched":
            field_name = {"exact": "exact_matches", "alias": "alias_matches", "fuzzy": "fuzzy_matches"}[row.match_method]
            setattr(summary, field_name, getattr(summary, field_name) + 1)
        elif row.review_status == "needs_review":
            summary.needs_review += 1
        else:
            summary.unmatched += 1

        view = views.get(row.ingredient_id) if row.ingredient_id is not None else None
        items.append(ScreenedIngredient(
            position=row.position,
            original_name=row.original_extracted_name,
            normalized_name=row.normalized_extracted_name,
            extraction_confidence=row.extraction_confidence,
            is_readable=row.is_readable,
            ingredient_id=row.ingredient_id,
            canonical_name=view.canonical_name if view else None,
            category=view.category if view else None,
            description=view.description if view else None,
            match_method=row.match_method,
            match_confidence=row.match_confidence,
            review_status=row.review_status,
            match_note=row.match_note,
            candidates=[CandidateOut(**c) for c in row.candidates or []],
            assessment_status=view.assessment_status if view else "unresolved",
            assessments=view.assessments if view else [],
            sources=view.sources if view else [],
        ))

    resolved = [i for i in items if i.ingredient_id is not None]
    unresolved = [i for i in items if i.ingredient_id is None]
    with_assessments = sum(1 for i in resolved if i.assessments)
    limitations = []
    if unresolved:
        limitations.append(f"{len(unresolved)} ingredient(s) could not be confidently identified and were not assessed.")
    if len(resolved) - with_assessments:
        limitations.append(f"{len(resolved) - with_assessments} identified ingredient(s) have no assessment records "
                           "in this database (insufficient evidence, not evidence of safety).")
    if screening.extraction_status == "partial":
        limitations.append("Parts of the label were unreadable or not extracted; the ingredient list may be incomplete.")
    if any(a.verification_status != "verified" for i in resolved for a in i.assessments):
        limitations.append("Some assessments are curated summaries that have not been re-verified against "
                           "the current source text (see verification_status).")
    limitations.append("Regulatory statuses are jurisdiction-specific; concentrations in this product are unknown.")

    if not items:
        overall = "no_ingredients_found"
    elif unresolved or screening.extraction_status == "partial":
        overall = "completed_with_review"
    else:
        overall = "completed"

    return ScreeningResponse(
        screening_id=screening.id,
        created_at=screening.created_at,
        product=ProductInfo(name=screening.product_name, brand=screening.brand),
        extraction=ExtractionInfo(
            status=screening.extraction_status,
            total_extracted=screening.total_ingredients,
            unreadable_sections=screening.unreadable_sections or [],
            notes=screening.extraction_notes,
            model=screening.model,
        ),
        matching_summary=summary,
        ingredients=items,
        evidence_summary=EvidenceSummary(
            total_ingredients=len(items),
            resolved=len(resolved),
            with_assessments=with_assessments,
            insufficient_evidence=sum(1 for i in resolved if i.assessment_status == "insufficient_evidence"),
            unresolved=len(unresolved),
            unresolved_ingredients=[i.original_name for i in unresolved],
            limitations=limitations,
        ),
        overall_status=overall,
    )


class ScreeningService:
    def __init__(self, session: Session, settings: Settings, extractor: ExtractionClient) -> None:
        self.session = session
        self.settings = settings
        self.extractor = extractor

    async def screen(self, raw: bytes, product_name: str | None = None,
                     brand: str | None = None) -> ScreeningOutcome:
        image = process_image(raw, self.settings.max_image_size_bytes)
        gemini = await self.extractor.extract(image)  # the single LLM call
        return await run_in_threadpool(self.resolve_and_store, image, gemini, product_name, brand)

    def matcher(self) -> MatchingService:
        return MatchingService(
            get_index(self.session),
            auto_threshold=self.settings.fuzzy_auto_match_threshold,
            review_threshold=self.settings.fuzzy_review_threshold,
            ambiguity_margin=self.settings.fuzzy_ambiguity_margin,
        )

    def resolve_and_store(self, image: ProcessedImage, gemini: GeminiResult,
                          product_name: str | None, brand: str | None) -> ScreeningOutcome:
        extraction = clean_extraction(gemini.extraction)
        matcher = self.matcher()
        matches = [matcher.match(i.original_name) for i in extraction.ingredients]

        matched = sum(1 for m in matches if m.review_status == "matched")
        screening = Screening(
            product_name=product_name or extraction.product_name,
            brand=brand or extraction.brand,
            extraction_status=extraction.status,
            extraction_notes=extraction.notes or None,
            unreadable_sections=extraction.unreadable_sections,
            model=gemini.model,
            total_ingredients=len(matches),
            matched_ingredients=matched,
            unmatched_ingredients=len(matches) - matched,
            ingredients=[
                ScreeningIngredient(
                    position=item.position,
                    ingredient_id=m.ingredient_id,
                    original_extracted_name=item.original_name,
                    normalized_extracted_name=m.normalized_name,
                    match_method=m.match_method,
                    match_confidence=m.match_confidence,
                    review_status=m.review_status,
                    extraction_confidence=item.confidence,
                    is_readable=item.is_readable,
                    candidates=[c.__dict__ for c in m.candidates],
                    match_note=m.note,
                )
                for item, m in zip(extraction.ingredients, matches)
            ],
        )
        save_screening(self.session, screening)
        logger.info("screening stored id=%d status=%s total=%d matched=%d",
                    screening.id, extraction.status, len(matches), matched)
        return ScreeningOutcome(build_response(self.session, screening), image, gemini, extraction, matches)
