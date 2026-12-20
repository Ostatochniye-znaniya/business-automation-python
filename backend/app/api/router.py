from fastapi import APIRouter

from app.modules.catalog.management import router as directory_router
from app.modules.catalog.router import router as catalog_router
from app.modules.dashboard.router import router as dashboard_router
from app.modules.groups.recommendation_router import router as recommendations_router
from app.modules.orders.router import router as orders_router
from app.modules.periods.router import router as periods_router
from app.modules.reports.router import router as documents_router
from app.modules.results.router import router as statements_router
from app.modules.testing.admin_router import router as checks_router
from app.modules.testing.notifications import router as notifications_router
from app.modules.testing.workflow import router as workflow_router
from app.modules.users.administration import router as administration_router
from app.modules.users.auth_router import router as auth_router
from app.modules.users.imports import router as imports_router

router = APIRouter()
for routes in (
    auth_router,
    periods_router,
    catalog_router,
    checks_router,
    notifications_router,
    recommendations_router,
    dashboard_router,
    workflow_router,
    statements_router,
    documents_router,
    administration_router,
    orders_router,
    imports_router,
    directory_router,
):
    router.include_router(routes)
