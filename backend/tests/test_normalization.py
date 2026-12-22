import pytest

from app.services.normalization_service import normalize_ingredient_name as norm


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Aqua  ", "aqua"),
        ("GLYCERIN", "glycerin"),
        ("Sodium   Hyaluronate", "sodium hyaluronate"),
        ("Glycerin ", "glycerin"),  # non-breaking space
        ("Nia​cinamide", "niacinamide"),  # zero-width space
        ("ﬁcus carica fruit extract", "ficus carica fruit extract"),  # NFKC ligature
        ("C12–15 Alkyl Benzoate", "c12-15 alkyl benzoate"),  # en dash
        ("Caprylic / Capric Triglyceride", "caprylic/capric triglyceride"),
        ("Aloe Barbadensis Leaf Juice*", "aloe barbadensis leaf juice"),
        ("Sodium Hydroxide.", "sodium hydroxide"),
        ("Fragrance Q.S.", "fragrance"),
        ("Virana (Vetiveria Zizanioides) Root Extract 10mg", "virana (vetiveria zizanioides) root extract"),
        ("Niacinamide 5%", "niacinamide"),
        ("C.I. 19140", "ci 19140"),
        ("CI19140", "ci 19140"),
        ("( Water )", "(water)"),
    ],
)
def test_normalization(raw: str, expected: str) -> None:
    assert norm(raw) == expected


@pytest.mark.parametrize(
    "meaningful",
    ["PEG-100 Stearate", "Benzophenone-3", "Polysorbate 20", "Ceteareth-20", "Ceramide 3", "Vitamin B3",
     "Acrylates/C10-30 Alkyl Acrylate Crosspolymer", "Aqua (Water)"],
)
def test_keeps_identity_characters(meaningful: str) -> None:
    """Hyphens, digits, slashes and parentheses carry identity and must survive."""
    assert norm(meaningful) == meaningful.casefold()


@pytest.mark.parametrize("raw", ["Fragrance Q.S.", "  C.I. 19140 ", "Shea Butter**", "Caprylic / Capric"])
def test_idempotent(raw: str) -> None:
    assert norm(norm(raw)) == norm(raw)


def test_empty() -> None:
    assert norm("   ") == ""
