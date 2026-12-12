import logging
from contextlib import asynccontextmanager
from time import perf_counter

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy.exc import SQLAlchemyError

from app.api.router import api_router
from app.core.config import get_settings
from app.core.exception_handlers import register_exception_handlers
from app.core.logging import configure_logging
from app.core.logs import record_failure
from app.db.demo import seed_demo_data
from app.db.schema import verify_migration, verify_schema
from app.db.session import engine, session_factory


@asynccontextmanager
async def lifespan(application: FastAPI):
    try:
        settings = get_settings()
        async with engine.connect() as connection:
            await verify_schema(connection)
        if settings.DEMO_DATA:
            async with session_factory.begin() as session:
                await seed_demo_data(session)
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
        try:
            response = await call_next(request)
        except Exception as exc:
            await record_failure(request, status_code=500, exception_type=type(exc).__name__)
            raise
        if response.status_code >= 500:
            response.headers["X-Trace-Id"] = await record_failure(
                request, status_code=response.status_code
            )
        logging.getLogger("app.http").info(
            "%s %s status=%s duration_ms=%.1f",
            request.method,
            request.url.path,
            response.status_code,
            (perf_counter() - started) * 1000,
        )
        return response

    application.include_router(api_router, prefix=settings.API_PREFIX)

    @application.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        try:
            async with engine.connect() as connection:
                await verify_migration(connection)
        except (RuntimeError, SQLAlchemyError) as exc:
            raise HTTPException(status_code=503, detail="База данных не готова") from exc
        return {"status": "ok"}

    return application


app = create_app()
