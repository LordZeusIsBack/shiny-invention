from typing import Any

from sqlalchemy import JSON, CheckConstraint, Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

MATCH_METHODS = ("exact", "alias", "fuzzy", "unmatched")
REVIEW_STATUSES = ("matched", "needs_review", "unmatched")


class ScreeningIngredient(Base):
    __tablename__ = "screening_ingredients"
    __table_args__ = (
        UniqueConstraint("screening_id", "position", name="uq_screening_position"),
        CheckConstraint(
            "match_method IN ('exact', 'alias', 'fuzzy', 'unmatched')", name="match_method"
        ),
        CheckConstraint(
            "review_status IN ('matched', 'needs_review', 'unmatched')", name="review_status"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    screening_id: Mapped[int] = mapped_column(
        ForeignKey("screening_history.id", ondelete="CASCADE"), index=True
    )
    # SET NULL keeps screening history readable if a canonical ingredient is ever removed.
    ingredient_id: Mapped[int | None] = mapped_column(
        ForeignKey("ingredients.id", ondelete="SET NULL"), index=True
    )
    original_extracted_name: Mapped[str] = mapped_column(String(512))
    normalized_extracted_name: Mapped[str] = mapped_column(String(512))
    match_method: Mapped[str] = mapped_column(String(16))
    match_confidence: Mapped[float] = mapped_column(Float, default=0)
    review_status: Mapped[str] = mapped_column(String(16))
    position: Mapped[int]
    extraction_confidence: Mapped[float | None] = mapped_column(Float)
    is_readable: Mapped[bool] = mapped_column(default=True)
    candidates: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    match_note: Mapped[str | None] = mapped_column(String(512))

    screening: Mapped["Screening"] = relationship(back_populates="ingredients")  # noqa: F821
    ingredient: Mapped["Ingredient | None"] = relationship()  # noqa: F821
