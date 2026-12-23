import logging
from contextlib import asynccontextmanager
from time import perf_counter

from fastapi import FastAPI, Request

from app.api.router import router
from app.core.config import get_settings
from app.core.exception_handlers import register_exception_handlers
from app.core.logging import configure_logging
from app.db.demo import seed_demo
from app.db.schema import verify_migration, verify_schema
from app.db.session import engine, session_factory
from app.modules.users.mock_auth import ensure_mock_users


@asynccontextmanager
async def lifespan(application: FastAPI):
    try:
        async with engine.connect() as conn:
            await verify_schema(conn)
        if get_settings().DEMO_DATA:
            async with session_factory.begin() as session:
                await seed_demo(session)
        if get_settings().MOCK_AUTH_ENABLED:
            async with session_factory.begin() as session:
                await ensure_mock_users(session)
        yield
    finally:
        await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)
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

    application.include_router(router, prefix=settings.API_PREFIX)

    @application.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        async with engine.connect() as conn:
            await verify_migration(conn)
        return {"status": "ok"}

    return application


app = create_app()
