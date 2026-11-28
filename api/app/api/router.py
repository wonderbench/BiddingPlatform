from fastapi import APIRouter

from app.api.health import router as health_router
from app.domains.auth.api import router as auth_router
from app.domains.jobs.api import router as jobs_router
from app.domains.chapters.api import router as chapters_router
from app.domains.export.api import router as export_router
from app.domains.knowledge.api import router as knowledge_router
from app.domains.audit.api import router as audit_router
from app.domains.images.api import router as images_router
from app.domains.enterprise.api import router as enterprise_router
from app.domains.outline.api import router as outline_router
from app.domains.parse.api import router as parse_router
from app.domains.plan.api import router as plan_router
from app.domains.projects.api import router as projects_router
from app.domains.settings_ai.api import router as settings_ai_router
from app.domains.admin.api import router as admin_router
from app.domains.admin.cost_api import router as admin_cost_router

api_router = APIRouter()
api_router.include_router(health_router, tags=["health"])
api_router.include_router(auth_router)
api_router.include_router(projects_router)
api_router.include_router(settings_ai_router)
api_router.include_router(admin_router)
api_router.include_router(admin_cost_router)
api_router.include_router(parse_router)
api_router.include_router(plan_router)
api_router.include_router(outline_router)
api_router.include_router(chapters_router)
api_router.include_router(export_router)
api_router.include_router(knowledge_router)
api_router.include_router(audit_router)
api_router.include_router(images_router)
api_router.include_router(enterprise_router)
api_router.include_router(jobs_router)
