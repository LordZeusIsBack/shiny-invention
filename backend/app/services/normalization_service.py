"""Deterministic text normalisation for ingredient matching.

The normalised form is used only for matching; the original extracted text is always kept separately.
Rules are deliberately conservative: hyphens, parentheses, digits, slashes and chemical suffixes are
kept because they carry identity (e.g. "PEG-100 Stearate", "C12-15 Alkyl Benzoate", "Benzophenone-3").
"""

import re
import unicodedata

# Zero-width and invisible formatting characters OCR/LLMs sometimes emit.
_INVISIBLE = dict.fromkeys(map(ord, "​‌‍⁠﻿­"), None)
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−﹘﹣－"), "-")
_QUOTES = {**dict.fromkeys(map(ord, "‘’‚‛′´`"), "'"),
           **dict.fromkeys(map(ord, "“”„‟″"), '"')}

# Label annotations that describe amount, not identity: "10mg", "0.5 %", "q.s.", "qs".
_TRAILING_AMOUNT = re.compile(
    r"(?:[\s,]+(?:q\.?\s?s\.?|\d+(?:[.,]\d+)?\s?(?:mg|mcg|µg|g|ml|%|w/w|w/v|ppm)))+$"
)
# Footnote markers on organic/natural ingredients: "Aloe Barbadensis Leaf Juice*", "Shea Butter**".
_TRAILING_MARKERS = re.compile(r"[\s*†‡^°]+$")
_EDGE_PUNCT = re.compile(r"^[\s.,;:·•\-]+|[\s.,;:·•]+$")
_COLOUR_INDEX = re.compile(r"\bc\.?\s?i\.?\s?(\d{5})\b")


def normalize_ingredient_name(text: str) -> str:
    """Return the matching key for an ingredient name. Idempotent."""
    value = unicodedata.normalize("NFKC", text)  # also maps non-breaking spaces to plain spaces
    value = value.translate(_INVISIBLE).translate(_DASHES).translate(_QUOTES)
    value = value.casefold()
    value = re.sub(r"\s+", " ", value).strip()

    value = _TRAILING_MARKERS.sub("", value)
    value = _EDGE_PUNCT.sub("", value)
    value = _TRAILING_AMOUNT.sub("", value)
    value = _EDGE_PUNCT.sub("", value)

    # Spacing around joiners is an OCR artefact: "caprylic / capric" -> "caprylic/capric".
    value = re.sub(r"\s*([/\-])\s*", r"\1", value)
    value = re.sub(r"\(\s+", "(", value)
    value = re.sub(r"\s+\)", ")", value)
    # Colour Index numbers: "C.I. 19140", "CI19140", "c.i.19140" -> "ci 19140".
    value = _COLOUR_INDEX.sub(r"ci \1", value)
    return re.sub(r"\s+", " ", value).strip()
