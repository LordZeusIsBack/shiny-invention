from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, Date, DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

ASSESSMENT_TYPES = (
    "regulatory_status",
    "irritation",
    "sensitisation",
    "comedogenicity",
    "labelling_requirement",
)
EVIDENCE_LEVELS = ("regulatory", "expert_panel", "peer_reviewed", "limited", "demo")


class IngredientAssessment(Base):
    __tablename__ = "ingredient_assessments"
    __table_args__ = (
        UniqueConstraint(
            "ingredient_id", "assessment_type", "jurisdiction", "source_name",
            name="uq_assessment_natural_key",
        ),
        CheckConstraint(
            "evidence_level IN ('regulatory', 'expert_panel', 'peer_reviewed', 'limited', 'demo')",
            name="evidence_level",
        ),
        CheckConstraint(
            "verification_status IN ('verified', 'curated_unverified', 'demo')",
            name="verification_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ingredient_id: Mapped[int] = mapped_column(
        ForeignKey("ingredients.id", ondelete="CASCADE"), index=True
    )
    assessment_type: Mapped[str] = mapped_column(String(64), index=True)
    assessment_value: Mapped[str] = mapped_column(String(64))
    assessment_summary: Mapped[str] = mapped_column(Text)
    conditions: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    evidence_level: Mapped[str] = mapped_column(String(32))
    # Empty string (not NULL) when not jurisdiction-specific, so the unique constraint works in SQLite.
    jurisdiction: Mapped[str] = mapped_column(String(32), default="")
    source_name: Mapped[str] = mapped_column(String(255))
    source_url: Mapped[str | None] = mapped_column(String(512))
    source_date: Mapped[date | None] = mapped_column(Date)
    last_verified_at: Mapped[date | None] = mapped_column(Date)
    verification_status: Mapped[str] = mapped_column(String(32), default="curated_unverified")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    ingredient: Mapped["Ingredient"] = relationship(back_populates="assessments")  # noqa: F821
