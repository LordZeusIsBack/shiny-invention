from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict


class AssessmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    assessment_type: str
    assessment_value: str
    assessment_summary: str
    conditions: dict[str, Any] | None
    evidence_level: str
    jurisdiction: str
    source_name: str
    source_url: str | None
    source_date: date | None
    last_verified_at: date | None
    verification_status: str


class SourceRef(BaseModel):
    name: str
    url: str | None
