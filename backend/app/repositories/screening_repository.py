from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Screening


def save_screening(session: Session, screening: Screening) -> Screening:
    try:
        session.add(screening)
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(screening)
    return screening


def get_screening(session: Session, screening_id: int) -> Screening | None:
    return session.scalar(
        select(Screening).where(Screening.id == screening_id).options(selectinload(Screening.ingredients))
    )


def list_screenings(session: Session, limit: int, offset: int) -> tuple[int, list[Screening]]:
    total = session.scalar(select(func.count(Screening.id))) or 0
    items = session.scalars(
        select(Screening).order_by(Screening.created_at.desc(), Screening.id.desc()).limit(limit).offset(offset)
    ).all()
    return total, list(items)
