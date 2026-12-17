from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import Ingredient, IngredientAlias
from app.services.normalization_service import normalize_ingredient_name


def search_ingredients(session: Session, name: str | None, category: str | None,
                       limit: int, offset: int) -> tuple[int, list[Ingredient]]:
    """Substring search over canonical names, common names and aliases (all parameterised)."""
    query = select(Ingredient)
    if name:
        pattern = f"%{normalize_ingredient_name(name)}%"
        alias_hit = select(IngredientAlias.ingredient_id).where(IngredientAlias.normalized_alias.like(pattern))
        query = query.where(or_(
            Ingredient.normalized_name.like(pattern),
            func.lower(Ingredient.common_name).like(pattern),
            Ingredient.id.in_(alias_hit),
        ))
    if category:
        query = query.where(Ingredient.category == category)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = session.scalars(query.order_by(Ingredient.inci_name).limit(limit).offset(offset)).all()
    return total, list(items)


def get_ingredient(session: Session, ingredient_id: int) -> Ingredient | None:
    return session.scalar(
        select(Ingredient)
        .where(Ingredient.id == ingredient_id)
        .options(selectinload(Ingredient.aliases), selectinload(Ingredient.assessments))
    )


def list_categories(session: Session) -> list[str]:
    return list(session.scalars(select(Ingredient.category).distinct().order_by(Ingredient.category)))
