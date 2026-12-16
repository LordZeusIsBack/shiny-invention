"""Schemas for curated dataset files (data/*.json) and for import reports."""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

Category = Literal[
    "solvent", "humectant", "emollient", "occlusive", "surfactant", "preservative", "antioxidant",
    "exfoliant", "emulsifier", "thickener", "fragrance", "uv_filter", "skin_conditioning",
    "botanical_extract", "ph_adjuster", "chelating_agent", "colorant", "other",
]
VerificationStatus = Literal["verified", "curated_unverified", "demo"]
AssessmentType = Literal[
    "regulatory_status", "irritation", "sensitisation", "comedogenicity", "labelling_requirement",
]
EvidenceLevel = Literal["regulatory", "expert_panel", "peer_reviewed", "limited", "demo"]

_Name = Field(min_length=1, max_length=255)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class IngredientRecord(_Strict):
    inci_name: str = _Name
    common_name: str | None = None
    category: Category
    description: str | None = None
    source_name: str | None = None
    source_url: HttpUrl | None = None
    verification_status: VerificationStatus = "curated_unverified"


class AliasRecord(_Strict):
    alias: str = _Name
    inci_name: str = _Name
    source: str = Field(min_length=1, max_length=512)


class AssessmentRecord(_Strict):
    inci_name: str = _Name
    assessment_type: AssessmentType
    assessment_value: str = Field(min_length=1, max_length=64)
    assessment_summary: str = Field(min_length=1)
    conditions: dict[str, Any] | None = None
    evidence_level: EvidenceLevel
    jurisdiction: str = Field(default="", max_length=32)
    # Every assessment must name its source; there is no anonymous assessment.
    source_name: str = Field(min_length=1, max_length=255)
    source_url: HttpUrl | None = None
    source_date: date | None = None
    last_verified_at: date | None = None
    verification_status: VerificationStatus = "curated_unverified"

    @field_validator("jurisdiction", mode="before")
    @classmethod
    def _none_to_empty(cls, value: object) -> object:
        return "" if value is None else value


class DatasetPayload(BaseModel):
    """Combined import format used by scripts/import_ingredients.py and the admin endpoint."""

    ingredients: list[dict[str, Any]] = []
    aliases: list[dict[str, Any]] = []
    assessments: list[dict[str, Any]] = []


class TableReport(BaseModel):
    inserted: int = 0
    updated: int = 0
    skipped: int = 0
    invalid: int = 0


class ImportReport(BaseModel):
    ingredients: TableReport = TableReport()
    aliases: TableReport = TableReport()
    assessments: TableReport = TableReport()
    errors: list[str] = []
