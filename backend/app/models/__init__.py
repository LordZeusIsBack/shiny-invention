"""Import every model so Base.metadata is complete (Alembic and create_all rely on this)."""

from app.models.alias import IngredientAlias
from app.models.assessment import IngredientAssessment
from app.models.ingredient import Ingredient
from app.models.screening import Screening
from app.models.screening_ingredient import ScreeningIngredient

__all__ = ["Ingredient", "IngredientAlias", "IngredientAssessment", "Screening", "ScreeningIngredient"]
