"""Matching tests. Synthetic index entries here are demonstration data for testing only."""

import pytest
from rapidfuzz import fuzz
from sqlalchemy.orm import Session

from app.services.matching_service import IngredientIndex, MatchingService, _Entry, get_index


def demo_index(*names: str, aliases: dict[str, str] | None = None) -> IngredientIndex:
    entries = [_Entry(i, n, n, "canonical") for i, n in enumerate(names, start=1)]
    ids = {n: i for i, n in enumerate(names, start=1)}
    entries += [_Entry(ids[target], target, alias, "alias") for alias, target in (aliases or {}).items()]
    return IngredientIndex(entries)


@pytest.fixture
def matcher(seeded_session: Session) -> MatchingService:
    return MatchingService(get_index(seeded_session))


def test_exact(matcher: MatchingService) -> None:
    r = matcher.match("  NIACINAMIDE ")
    assert (r.match_method, r.review_status, r.canonical_name, r.match_confidence) == (
        "exact", "matched", "Niacinamide", 100)
    assert r.original_name == "  NIACINAMIDE "
    assert r.normalized_name == "niacinamide"


@pytest.mark.parametrize(("label", "canonical"), [
    ("Water", "Aqua"), ("Glycerine", "Glycerin"), ("Vitamin E", "Tocopherol"),
    ("Fragrance Q.S.", "Parfum"), ("Tartrazine", "CI 19140"), ("Ceramide 3", "Ceramide NP"),
])
def test_alias_resolves_to_canonical(matcher: MatchingService, label: str, canonical: str) -> None:
    r = matcher.match(label)
    assert (r.match_method, r.review_status, r.canonical_name) == ("alias", "matched", canonical)


def test_colour_index_format(matcher: MatchingService) -> None:
    assert matcher.match("C.I. 19140").canonical_name == "CI 19140"


def test_parenthetical_same_ingredient(matcher: MatchingService) -> None:
    r = matcher.match("Aqua (Water)")
    assert (r.canonical_name, r.review_status) == ("Aqua", "matched")
    assert r.note


def test_parenthetical_botanical_name(matcher: MatchingService) -> None:
    r = matcher.match("Virana (Vetiveria Zizanioides) Root Extract 10mg")
    assert (r.canonical_name, r.review_status) == ("Vetiveria Zizanioides Root Extract", "matched")


def test_parenthetical_conflict_needs_review(matcher: MatchingService) -> None:
    r = matcher.match("Sodium Hyaluronate (Hyaluronic Acid)")
    assert r.review_status == "needs_review"
    assert r.ingredient_id is None and r.canonical_name is None
    assert {c.canonical_name for c in r.candidates} == {"Sodium Hyaluronate", "Hyaluronic Acid"}


def test_fuzzy_auto_match_long_name(matcher: MatchingService) -> None:
    r = matcher.match("Caprylic/Capric Triglycerid")
    assert (r.match_method, r.review_status, r.canonical_name) == ("fuzzy", "matched", "Caprylic/Capric Triglyceride")
    assert r.match_confidence >= 95


def test_short_typo_goes_to_review(matcher: MatchingService) -> None:
    r = matcher.match("Glycerln")
    assert (r.match_method, r.review_status, r.ingredient_id) == ("fuzzy", "needs_review", None)
    assert r.candidates[0].canonical_name == "Glycerin"


def test_ambiguous_not_auto_selected(matcher: MatchingService) -> None:
    r = matcher.match("Ceramide P")  # equally close to Ceramide NP and Ceramide AP
    assert r.review_status == "needs_review"
    assert r.canonical_name is None
    assert {"Ceramide NP", "Ceramide AP"} <= {c.canonical_name for c in r.candidates}


def test_different_number_never_auto_matches() -> None:
    m = MatchingService(demo_index("Polyglyceryl-10 Laurate Demo Ingredient"))
    r = m.match("Polyglyceryl-6 Laurate Demo Ingredient")
    assert fuzz.ratio("polyglyceryl-6 laurate demo ingredient", "polyglyceryl-10 laurate demo ingredient") >= 95
    assert r.review_status == "needs_review"


def test_unmatched_stays_unknown(matcher: MatchingService) -> None:
    r = matcher.match("Body & Hand Lotion Base Q.S.")
    assert (r.ingredient_id, r.canonical_name, r.match_method, r.review_status) == (
        None, None, "unmatched", "unmatched")


def test_substring_is_not_a_match(matcher: MatchingService) -> None:
    """'Benzoate' must not match 'Sodium Benzoate' (partial-ratio style false positive)."""
    assert matcher.match("Benzoate").review_status == "unmatched"


def test_similar_but_different_substance(matcher: MatchingService) -> None:
    r = matcher.match("Polysorbate 60")  # not in the DB; 20 and 80 are different substances
    assert r.review_status == "needs_review" and r.ingredient_id is None


def test_empty_name(matcher: MatchingService) -> None:
    assert matcher.match("  ").review_status == "unmatched"


# --- threshold boundaries (synthetic strings; ratio = 100 * (1 - distance / total length)) ---

def test_boundary_exactly_auto_threshold() -> None:
    m = MatchingService(demo_index("abcdefghijklmnopqrst"))
    query = "abcdefghijklmnopqrsx"  # one substitution in 20 chars -> 95.0
    assert fuzz.ratio(query, "abcdefghijklmnopqrst") == 95.0
    assert m.match(query).review_status == "matched"


def test_boundary_just_below_auto_threshold() -> None:
    m = MatchingService(demo_index("abcdefghijklmnopqrs"))
    query = "abcdefghijklmnopqrx"  # 19 chars -> 94.74
    assert m.match(query).review_status == "needs_review"


def test_boundary_exactly_review_threshold() -> None:
    m = MatchingService(demo_index("abcde"))
    assert fuzz.ratio("abcdx", "abcde") == 80.0
    r = m.match("abcdx")
    assert (r.review_status, r.match_confidence) == ("needs_review", 80.0)


def test_boundary_below_review_threshold() -> None:
    m = MatchingService(demo_index("abcdef"))
    assert m.match("abcxyz").review_status == "unmatched"


def test_ambiguity_margin() -> None:
    m = MatchingService(demo_index("abcdefghijklmnopqrst", "abcdefghijklmnopqrsu"), ambiguity_margin=3)
    r = m.match("abcdefghijklmnopqrsv")  # 95 vs 95
    assert r.review_status == "needs_review" and len(r.candidates) == 2


def test_alias_and_canonical_of_same_ingredient_not_ambiguous() -> None:
    m = MatchingService(demo_index("abcdefghijklmnopqrst", aliases={"abcdefghijklmnopqrsu": "abcdefghijklmnopqrst"}))
    assert m.match("abcdefghijklmnopqrsv").review_status == "matched"


def test_custom_thresholds() -> None:
    m = MatchingService(demo_index("abcde"), auto_threshold=80, review_threshold=70)
    assert m.match("abcdx").review_status == "matched"


def test_invalid_threshold_order() -> None:
    with pytest.raises(ValueError):
        MatchingService(demo_index("x"), auto_threshold=70, review_threshold=80)


def test_index_cache_refreshes_after_change(seeded_session: Session) -> None:
    from app.models import Ingredient

    first = get_index(seeded_session)
    assert get_index(seeded_session) is first
    seeded_session.add(Ingredient(inci_name="Demo Ingredient", normalized_name="demo ingredient",
                                  category="other", verification_status="demo"))
    seeded_session.commit()
    assert get_index(seeded_session) is not first
