from fastapi import APIRouter

from app.ef import (
    administration,
    auth,
    catalog,
    directory,
    documents,
    imports,
    orders,
    statements,
    workflow,
)

router = APIRouter()
for module in (
    auth,
    catalog,
    workflow,
    statements,
    documents,
    administration,
    orders,
    imports,
    directory,
):
    router.include_router(module.router)
