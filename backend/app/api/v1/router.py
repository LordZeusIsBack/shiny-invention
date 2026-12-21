from fastapi import APIRouter

from app.api.v1.endpoints import history, ingredients, screening

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(screening.router)
api_router.include_router(ingredients.router)
api_router.include_router(history.router)
