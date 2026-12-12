from fastapi import APIRouter

from app.integrations.sync import router as imports_router
from app.modules.dashboard.router import router as statistics_router
from app.modules.disciplines.router import router as disciplines_router
from app.modules.groups.catalog_router import router as catalog_router
from app.modules.groups.directory import router as directory_router
from app.modules.groups.planning import router as planning_router
from app.modules.orders.router import router as orders_router
from app.modules.periods.router import router as semesters_router
from app.modules.reports.exports import router as export_router
from app.modules.reports.review import router as reports_router
from app.modules.reports.router import router as documents_router
from app.modules.reports.schedules import router as schedules_router
from app.modules.results.router import router as results_router
from app.modules.testing.router import router as testing_router
from app.modules.users.administration import router as admin_router
from app.modules.users.auth_router import router as auth_router
from app.modules.users.router import router as users_router

api_router = APIRouter()
for router in (
    auth_router,
    users_router,
    imports_router,
    testing_router,
    planning_router,
    disciplines_router,
    documents_router,
    export_router,
    orders_router,
    statistics_router,
    admin_router,
    directory_router,
    catalog_router,
    schedules_router,
    semesters_router,
    reports_router,
    results_router,
):
    api_router.include_router(router)
