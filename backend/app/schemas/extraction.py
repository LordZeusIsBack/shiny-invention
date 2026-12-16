"""Structured output expected from the vision model. Also used as Gemini's response schema."""

from pydantic import BaseModel, Field


class ExtractedIngredient(BaseModel):
    original_name: str = Field(description="Ingredient exactly as printed, original spelling.")
    section: str = Field(description="Heading this ingredient is printed under, exactly as in sections_found.")
    position: int = Field(ge=1, description="1-based order on the label.")
    confidence: float = Field(ge=0, le=1, description="Confidence that the text was read correctly.")
    is_readable: bool = Field(description="False if the text is partly illegible.")


class GeminiExtraction(BaseModel):
    is_ingredient_label: bool = Field(description="True if the image shows a cosmetic ingredient list.")
    product_name: str | None = None
    brand: str | None = None
    # Listed before the ingredients so the model commits to every section; see clean_extraction.
    sections_found: list[str] = Field(
        description="Every ingredient-list heading on the label, in order, as printed. Empty string if the list has no heading."
    )
    ingredients: list[ExtractedIngredient] = []
    unreadable_sections: list[str] = Field(
        default=[], description="Short descriptions of label parts that could not be read."
    )
    extraction_notes: str = ""
