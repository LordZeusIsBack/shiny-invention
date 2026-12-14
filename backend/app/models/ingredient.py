from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

ASSESSMENT_STATUSES = ("known", "insufficient_evidence", "needs_review")
VERIFICATION_STATUSES = ("verified", "curated_unverified", "demo")


class Ingredient(Base):
    __tablename__ = "ingredients"
    __table_args__ = (
        CheckConstraint(
            "assessment_status IN ('known', 'insufficient_evidence', 'needs_review')",
            name="assessment_status",
        ),
        CheckConstraint(
            "verification_status IN ('verified', 'curated_unverified', 'demo')",
            name="verification_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    inci_name: Mapped[str] = mapped_column(String(255), unique=True)
    normalized_name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    common_name: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(64), index=True)
    assessment_status: Mapped[str] = mapped_column(String(32), default="insufficient_evidence")
    # Provenance of the identity/category record itself (not of any safety assessment).
    source_name: Mapped[str | None] = mapped_column(String(255))
    source_url: Mapped[str | None] = mapped_column(String(512))
    verification_status: Mapped[str] = mapped_column(String(32), default="curated_unverified")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    aliases: Mapped[list["IngredientAlias"]] = relationship(  # noqa: F821
        back_populates="ingredient", cascade="all, delete-orphan"
    )
    assessments: Mapped[list["IngredientAssessment"]] = relationship(  # noqa: F821
        back_populates="ingredient", cascade="all, delete-orphan"
    )
