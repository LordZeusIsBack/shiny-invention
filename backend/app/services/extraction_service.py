"""Post-validate model extraction: clean entries, fix ordering, decide extraction status."""

from dataclasses import dataclass

from app.schemas.extraction import ExtractedIngredient, GeminiExtraction


@dataclass(frozen=True)
class CleanExtraction:
    status: str  # success | partial | no_ingredients_found | not_an_ingredient_label
    ingredients: list[ExtractedIngredient]
    unreadable_sections: list[str]
    notes: str
    product_name: str | None
    brand: str | None


def _heading_key(heading: str) -> str:
    return " ".join(heading.casefold().split()).strip(" :.-")


def clean_extraction(extraction: GeminiExtraction) -> CleanExtraction:
    # Keep label order; the model's position numbers are trusted only for sorting, then renumbered.
    items = sorted(
        (i for i in extraction.ingredients if i.original_name.strip()),
        key=lambda i: i.position,
    )
    ingredients = [
        i.model_copy(update={"original_name": i.original_name.strip(), "position": n})
        for n, i in enumerate(items, start=1)
    ]
    unreadable = [s.strip() for s in extraction.unreadable_sections if s.strip()]
    # A heading the model saw but returned nothing for means the list is incomplete, never "success".
    covered = {_heading_key(i.section) for i in items}
    unreadable += [
        f"Section '{h.strip()}' was found but none of its ingredients were extracted."
        for h in extraction.sections_found
        if _heading_key(h) and _heading_key(h) not in covered
    ]

    if not extraction.is_ingredient_label:
        status = "not_an_ingredient_label"
    elif not ingredients:
        status = "no_ingredients_found"
    elif unreadable or any(not i.is_readable for i in ingredients):
        status = "partial"
    else:
        status = "success"
    return CleanExtraction(
        status=status,
        ingredients=ingredients if extraction.is_ingredient_label else [],
        unreadable_sections=unreadable,
        notes=extraction.extraction_notes.strip(),
        product_name=(extraction.product_name or "").strip() or None,
        brand=(extraction.brand or "").strip() or None,
    )
