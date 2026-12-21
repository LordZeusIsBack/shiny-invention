"""Human-readable pipeline report for the real-image test runner and the live pytest."""

import json

from app.services.screening_service import ScreeningOutcome


def format_report(outcome: ScreeningOutcome) -> str:
    r = outcome.response
    lines: list[str] = []
    add = lines.append

    def section(title: str) -> None:
        add("")
        add(f"== {title} " + "=" * max(0, 70 - len(title)))

    section("Image")
    img = outcome.image
    add(f"source format: {img.source_format}   sent to Gemini: {img.width}x{img.height} {img.mime_type}, "
        f"{len(img.data) / 1024:.0f} KB")
    add(f"model: {outcome.gemini.model}   attempts: {outcome.gemini.attempts}")

    section("1. Gemini raw extracted ingredient list")
    ex = outcome.gemini.extraction
    add(f"is_ingredient_label={ex.is_ingredient_label}  product={ex.product_name!r}  brand={ex.brand!r}")
    for i in ex.ingredients:
        flag = "" if i.is_readable else "  [NOT FULLY READABLE]"
        add(f"  {i.position:>2}. {i.original_name!r}  (confidence {i.confidence:.2f}){flag}")
    add(f"unreadable_sections: {ex.unreadable_sections}")
    add(f"extraction_notes: {ex.extraction_notes!r}")
    add(f"extraction status after validation: {outcome.extraction.status}")

    section("2. Normalised names")
    for m in outcome.matches:
        add(f"  {m.original_name!r:<55} -> {m.normalized_name!r}")

    def listing(title: str, items: list) -> None:  # type: ignore[type-arg]
        section(f"{title} ({len(items)})")
        for m in items:
            add(f"  {m.original_name!r} -> {m.canonical_name}  [confidence {m.match_confidence:g}]"
                + (f"  note: {m.note}" if m.note else ""))
        if not items:
            add("  (none)")

    matches = outcome.matches
    listing("3. Exact database matches", [m for m in matches if m.match_method == "exact" and m.review_status == "matched"])
    listing("4. Alias matches", [m for m in matches if m.match_method == "alias" and m.review_status == "matched"])
    listing("5. Fuzzy matches (auto-accepted)", [m for m in matches if m.match_method == "fuzzy" and m.review_status == "matched"])

    section("6. Matching confidence scores")
    for m in matches:
        add(f"  {m.match_confidence:>6.2f}  {m.match_method:<9} {m.review_status:<13} {m.original_name!r}")

    review = [m for m in matches if m.review_status == "needs_review"]
    section(f"7. Ambiguous / needs review ({len(review)})")
    for m in review:
        add(f"  {m.original_name!r}: {m.note}")
        for c in m.candidates:
            add(f"      candidate {c.canonical_name!r} via {c.matched_via} {c.matched_name!r}: {c.score:g}")
    if not review:
        add("  (none)")

    unmatched = [m for m in matches if m.review_status == "unmatched"]
    section(f"8. Unmatched ({len(unmatched)})")
    for m in unmatched:
        add(f"  {m.original_name!r}  (normalised {m.normalized_name!r})")
    if not unmatched:
        add("  (none)")

    section("9. Retrieved assessments")
    for ing in r.ingredients:
        if ing.ingredient_id is None:
            continue
        add(f"  {ing.canonical_name} [{ing.category}] status={ing.assessment_status}")
        for a in ing.assessments:
            add(f"      - {a.assessment_type} ({a.jurisdiction or 'n/a'}): {a.assessment_value}; "
                f"{a.assessment_summary}  [source: {a.source_name}; {a.verification_status}]")

    section("10. Final screening response (summary)")
    add(f"screening_id={r.screening_id}  overall_status={r.overall_status}")
    add(f"matching_summary={r.matching_summary.model_dump()}")
    es = r.evidence_summary
    add(f"resolved {es.resolved}/{es.total_ingredients}, with assessments {es.with_assessments}, "
        f"insufficient evidence {es.insufficient_evidence}, unresolved {es.unresolved}")
    for limitation in es.limitations:
        add(f"  limitation: {limitation}")
    add(f"disclaimer: {r.disclaimer}")
    return "\n".join(lines)


def response_json(outcome: ScreeningOutcome) -> str:
    data = {
        "gemini_raw_response": json.loads(outcome.gemini.raw_text) if outcome.gemini.raw_text else None,
        "screening_response": outcome.response.model_dump(mode="json"),
    }
    return json.dumps(data, indent=2, ensure_ascii=False)
