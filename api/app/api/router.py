from fastapi import APIRouter

from app.api.health import router as health_router
from app.domains.auth.api import router as auth_router
from app.domains.jobs.api import router as jobs_router
from app.domains.parse.api import router as parse_router
from app.domains.projects.api import router as projects_router
from app.domains.settings_ai.api import router as settings_ai_router

api_router = APIRouter()
api_router.include_router(health_router, tags=["health"])
api_router.include_router(auth_router)
api_router.include_router(projects_router)
api_router.include_router(settings_ai_router)
api_router.include_router(parse_router)
api_router.include_router(jobs_router)
