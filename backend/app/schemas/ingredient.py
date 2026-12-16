from pydantic import BaseModel, ConfigDict

from app.schemas.assessment import AssessmentOut


class AliasOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    alias: str
    source: str


class IngredientSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    inci_name: str
    common_name: str | None
    category: str
    assessment_status: str


class IngredientDetail(IngredientSummary):
    description: str | None
    source_name: str | None
    source_url: str | None
    verification_status: str
    aliases: list[AliasOut]
    assessments: list[AssessmentOut]


class IngredientSearchResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[IngredientSummary]
