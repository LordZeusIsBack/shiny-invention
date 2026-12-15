from datetime import datetime

from sqlalchemy import JSON, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Screening(Base):
    __tablename__ = "screening_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_name: Mapped[str | None] = mapped_column(String(255))
    brand: Mapped[str | None] = mapped_column(String(255))
    extraction_status: Mapped[str] = mapped_column(String(32))
    extraction_notes: Mapped[str | None] = mapped_column(Text)
    unreadable_sections: Mapped[list[str] | None] = mapped_column(JSON)
    model: Mapped[str | None] = mapped_column(String(128))
    total_ingredients: Mapped[int] = mapped_column(default=0)
    matched_ingredients: Mapped[int] = mapped_column(default=0)
    unmatched_ingredients: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    ingredients: Mapped[list["ScreeningIngredient"]] = relationship(  # noqa: F821
        back_populates="screening",
        cascade="all, delete-orphan",
        order_by="ScreeningIngredient.position",
    )
