import logging
from contextlib import asynccontextmanager
from time import perf_counter

from fastapi import FastAPI, Request

from app.api.router import api_router
from app.core.config import get_settings
from app.core.exception_handlers import register_exception_handlers
from app.core.logging import configure_logging
from app.db.base import register_models
from app.db.demo import seed_demo_data
from app.db.session import engine, session_factory


@asynccontextmanager
async def lifespan(application: FastAPI):
    try:
        if get_settings().DATABASE_LAYOUT == "ef":
            from app.db.schema import verify_schema
            from app.ef.demo import seed_demo

            async with engine.connect() as conn:
                await verify_schema(conn)
            if get_settings().DEMO_DATA:
                async with session_factory.begin() as session:
                    await seed_demo(session)
        elif get_settings().DEMO_DATA:
            async with session_factory() as session:
                await seed_demo_data(session)
        yield
    finally:
        await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)
    register_models()
    application = FastAPI(
        title=settings.APP_NAME, version="0.1.0", debug=settings.DEBUG, lifespan=lifespan
    )
    register_exception_handlers(application)

    @application.middleware("http")
    async def log_request(request: Request, call_next):
        started = perf_counter()
        response = await call_next(request)
        logging.getLogger("app.http").info(
            "%s %s status=%s duration_ms=%.1f",
            request.method,
            request.url.path,
            response.status_code,
            (perf_counter() - started) * 1000,
        )
        return response

    routes = api_router
    if settings.DATABASE_LAYOUT == "ef":
        from app.ef.router import router

        routes = router
    application.include_router(routes, prefix=settings.API_PREFIX)

    @application.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        if settings.DATABASE_LAYOUT == "ef":
            from app.db.schema import verify_migration

            async with engine.connect() as conn:
                await verify_migration(conn)
        return {"status": "ok"}

    return application


app = create_app()
