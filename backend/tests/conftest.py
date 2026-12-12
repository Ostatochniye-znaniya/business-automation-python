import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app


@pytest.fixture
def application(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DEMO_DATA", "false")
    monkeypatch.setenv("S3_ENDPOINT", "")
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
async def client(application):
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        yield client
