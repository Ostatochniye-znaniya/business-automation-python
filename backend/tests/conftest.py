import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app


@pytest.fixture
def application(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setenv("DEBUG", "false")
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
async def client(application):
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture
async def db_session(application, tmp_path, monkeypatch):
    """Run each integration scenario against the disposable MySQL fixture in a transaction."""
    import os

    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.core.config import get_settings
    from app.db.demo import seed_demo
    from app.db.dependencies import get_db_session
    from app.db.schema import verify_schema

    if not os.getenv("TEST_DATABASE_URL"):
        pytest.skip("Requires the disposable KnowledgeApp MySQL database")
    url = make_url(os.environ["TEST_DATABASE_URL"])
    if url.database != "knowledge_verification" or url.host not in {"localhost", "127.0.0.1"}:
        raise ValueError("Integration tests require a local knowledge_verification database")
    monkeypatch.setattr(get_settings(), "DEMO_DATA", True)
    monkeypatch.setattr(get_settings(), "REPORT_STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(get_settings(), "S3_ENDPOINT", None)
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            await connection.begin()
            await verify_schema(connection)
            async with AsyncSession(
                connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
            ) as session:
                async with session.begin():
                    await seed_demo(session)

                async def override_session():
                    try:
                        yield session
                    finally:
                        await session.rollback()

                application.dependency_overrides[get_db_session] = override_session
                yield session
    finally:
        application.dependency_overrides.pop(get_db_session, None)
        await engine.dispose()


@pytest.fixture
async def workflow(db_session, application):
    from app.modules.users.identity import DEMO_PREFIX, find_user, get_current_user

    actors = {
        role: await find_user(db_session, external_id=DEMO_PREFIX + role)
        for role in ("admin", "lpr", "teacher", "hod", "guest")
    }
    await db_session.rollback()
    context = {"actor": actors["admin"], **actors}
    application.dependency_overrides[get_current_user] = lambda: context["actor"]
    yield context
    application.dependency_overrides.pop(get_current_user, None)
