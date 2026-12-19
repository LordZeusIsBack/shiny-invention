"""Resolve extracted ingredient names to canonical ingredients. Pure Python + an in-memory name index.

Stages, in order (first hit wins):
  1. exact    - normalised name equals a canonical normalised name
  2. alias    - normalised name equals a registered normalised alias
  2b.         - label "A (B)" forms: if exactly one canonical ingredient is hit exactly (by name or alias)
               via "A" or via "B" substituted for "A (B)", it is matched with that stage's method.
               Two different ingredients hit -> needs_review.
  3. fuzzy    - RapidFuzz `fuzz.ratio` against every canonical name and alias.

Why `fuzz.ratio` as the single scorer: it is a normalised edit-distance similarity, so a score reflects
how many characters differ - which is what OCR misreads produce. `WRatio` and `partial_ratio` reward
substring overlap ("Benzoate" vs "Sodium Benzoate" scores 100 with partial_ratio), and
`token_set_ratio` ignores extra words; both would trade precision for recall, which this system must not
do. Word order is fixed in INCI names, so `token_sort_ratio` adds nothing. Scores are not combined.
Consequence: with the default 95 auto threshold, a one-character error auto-matches only in names of
about 20+ characters; shorter names go to review. That is intended.
"""

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Ingredient, IngredientAlias
from app.services.normalization_service import normalize_ingredient_name

_ONE_PAREN = re.compile(r"^(?P<before>[^()]*?)\s*\((?P<inner>[^()]+)\)\s*(?P<after>[^()]*)$")
_NUMBERS = re.compile(r"\d+")
MAX_CANDIDATES = 5


@dataclass(frozen=True)
class Candidate:
    ingredient_id: int
    canonical_name: str
    matched_name: str  # the canonical name or alias that produced the score
    matched_via: str  # "canonical" | "alias"
    score: float


@dataclass
class MatchResult:
    original_name: str
    normalized_name: str
    ingredient_id: int | None
    canonical_name: str | None
    match_method: str  # exact | alias | fuzzy | unmatched
    match_confidence: float
    review_status: str  # matched | needs_review | unmatched
    candidates: list[Candidate] = field(default_factory=list)
    note: str | None = None


@dataclass(frozen=True)
class _Entry:
    ingredient_id: int
    canonical_name: str
    name: str
    via: str


class IngredientIndex:
    """Snapshot of every canonical name and alias, keyed by normalised form."""

    def __init__(self, entries: list[_Entry]) -> None:
        self.canonical: dict[str, _Entry] = {}
        self.alias: dict[str, _Entry] = {}
        for entry in entries:
            target = self.canonical if entry.via == "canonical" else self.alias
            target[normalize_ingredient_name(entry.name)] = entry
        self._choices = list(self.canonical) + list(self.alias)
        self._entries = list(self.canonical.values()) + list(self.alias.values())

    @classmethod
    def from_session(cls, session: Session) -> "IngredientIndex":
        rows = session.execute(select(Ingredient.id, Ingredient.inci_name)).all()
        names = {i: n for i, n in rows}
        entries = [_Entry(i, n, n, "canonical") for i, n in rows]
        entries += [
            _Entry(i, names[i], a, "alias")
            for i, a in session.execute(select(IngredientAlias.ingredient_id, IngredientAlias.alias))
        ]
        return cls(entries)

    def __len__(self) -> int:
        return len(self._choices)

    def exact(self, normalized: str) -> tuple[_Entry, str] | None:
        if normalized in self.canonical:
            return self.canonical[normalized], "exact"
        if normalized in self.alias:
            return self.alias[normalized], "alias"
        return None

    def fuzzy(self, normalized: str, limit: int, cutoff: float) -> list[Candidate]:
        hits = process.extract(normalized, self._choices, scorer=fuzz.ratio, limit=limit, score_cutoff=cutoff)
        return [
            Candidate(e.ingredient_id, e.canonical_name, e.name, e.via, round(score, 2))
            for _, score, idx in hits
            for e in [self._entries[idx]]
        ]


_cache: dict[str, object] = {}


def get_index(session: Session) -> IngredientIndex:
    """Cached index, rebuilt only when ingredient or alias tables change (cheap fingerprint query)."""
    fingerprint = (
        session.scalar(select(func.count(Ingredient.id))),
        session.scalar(select(func.max(Ingredient.updated_at))),
        session.scalar(select(func.count(IngredientAlias.id))),
        session.scalar(select(func.max(IngredientAlias.id))),
    )
    if _cache.get("fingerprint") != fingerprint:
        _cache["index"] = IngredientIndex.from_session(session)
        _cache["fingerprint"] = fingerprint
    return _cache["index"]  # type: ignore[return-value]


def _paren_variants(normalized: str) -> list[str]:
    """For "virana (vetiveria zizanioides) root extract": ["virana root extract", "vetiveria zizanioides root extract"]."""
    m = _ONE_PAREN.match(normalized)
    if not m:
        return []
    before, inner, after = (m.group(g).strip() for g in ("before", "inner", "after"))
    variants = [" ".join(p for p in (before, after) if p), " ".join(p for p in (inner, after) if p)]
    return [v for v in dict.fromkeys(variants) if v and v != normalized]


class MatchingService:
    def __init__(self, index: IngredientIndex, auto_threshold: float = 95,
                 review_threshold: float = 80, ambiguity_margin: float = 3) -> None:
        if review_threshold > auto_threshold:
            raise ValueError("review threshold must not exceed auto-match threshold")
        self.index = index
        self.auto_threshold = auto_threshold
        self.review_threshold = review_threshold
        self.ambiguity_margin = ambiguity_margin

    def match(self, original_name: str) -> MatchResult:
        normalized = normalize_ingredient_name(original_name)
        base = {"original_name": original_name, "normalized_name": normalized}
        if not normalized:
            return MatchResult(**base, ingredient_id=None, canonical_name=None, match_method="unmatched",
                               match_confidence=0, review_status="unmatched", note="Empty name.")

        # Stages 1 and 2.
        hit = self.index.exact(normalized)
        if hit:
            entry, method = hit
            return MatchResult(**base, ingredient_id=entry.ingredient_id, canonical_name=entry.canonical_name,
                               match_method=method, match_confidence=100, review_status="matched")

        # Stage 2b: "A (B)" label forms.
        variant_hits = [(v, h) for v in _paren_variants(normalized) if (h := self.index.exact(v))]
        distinct = {h[0].ingredient_id for _, h in variant_hits}
        if len(distinct) == 1:
            variant, (entry, method) = variant_hits[0]
            return MatchResult(**base, ingredient_id=entry.ingredient_id, canonical_name=entry.canonical_name,
                               match_method=method, match_confidence=100, review_status="matched",
                               note=f"Matched on the label's parenthetical form: '{variant}'.")
        if len(distinct) > 1:
            candidates = [Candidate(e.ingredient_id, e.canonical_name, e.name, e.via, 100.0)
                          for _, (e, _m) in variant_hits]
            return MatchResult(**base, ingredient_id=None, canonical_name=None, match_method="unmatched",
                               match_confidence=100, review_status="needs_review", candidates=candidates,
                               note="The name and its parenthetical form refer to different ingredients.")

        # Stage 3: fuzzy, best score per distinct ingredient.
        best: dict[int, Candidate] = {}
        for query in [normalized, *_paren_variants(normalized)]:
            for cand in self.index.fuzzy(query, limit=MAX_CANDIDATES * 3, cutoff=self.review_threshold):
                if cand.ingredient_id not in best or cand.score > best[cand.ingredient_id].score:
                    best[cand.ingredient_id] = cand
        candidates = sorted(best.values(), key=lambda c: (-c.score, c.canonical_name))[:MAX_CANDIDATES]

        if not candidates:
            return MatchResult(**base, ingredient_id=None, canonical_name=None, match_method="unmatched",
                               match_confidence=0, review_status="unmatched")

        top = candidates[0]
        runner_up = candidates[1].score if len(candidates) > 1 else 0.0
        # Numbers carry chemical identity (PEG-40 vs PEG-100, Benzophenone-3 vs -4, CI 19140 vs 19141).
        same_numbers = _NUMBERS.findall(normalized) == _NUMBERS.findall(
            normalize_ingredient_name(top.matched_name))
        if top.score >= self.auto_threshold and top.score - runner_up >= self.ambiguity_margin and same_numbers:
            return MatchResult(**base, ingredient_id=top.ingredient_id, canonical_name=top.canonical_name,
                               match_method="fuzzy", match_confidence=top.score, review_status="matched",
                               candidates=candidates)
        if top.score < self.auto_threshold:
            note = "Similar names found; spelling similarity does not prove identity."
        elif not same_numbers:
            note = "Numbers in the name differ from the closest match; numbers distinguish different substances."
        else:
            note = f"Ambiguous: several ingredients score within {self.ambiguity_margin:g} points."
        return MatchResult(**base, ingredient_id=None, canonical_name=None, match_method="fuzzy",
                           match_confidence=top.score, review_status="needs_review",
                           candidates=candidates, note=note)
