"""Tests for rate limiting and brute-force protection on auth endpoints."""

import pytest

from app.core.exceptions import TooManyRequestsError
from app.core.rate_limiter import RateLimitRule, login_limiter


async def test_too_many_requests_error_maps_to_429(client, application):
    """TooManyRequestsError should produce an HTTP 429 response via the exception handler."""

    @application.get("/test-429")
    async def fail():
        raise TooManyRequestsError("Too fast")

    response = await client.get("/test-429")
    assert response.status_code == 429
    assert response.json() == {"detail": "Too fast"}


async def test_rate_limiter_blocks_and_resets_after_success(client, application, monkeypatch):
    from unittest.mock import AsyncMock

    from fastapi import HTTPException

    from app.db.dependencies import get_db_session
    from app.modules.users import auth_router

    monkeypatch.setenv("DEMO_DATA", "true")
    auth_router.get_settings.cache_clear()
    monkeypatch.setattr(login_limiter, "rule", RateLimitRule(max_attempts=2, window_seconds=60))
    await login_limiter.clear_key("127.0.0.1")
    failed = HTTPException(401, "Unknown")
    actor = auth_router.CurrentUser(
        id=1,
        full_name="Test",
        role="Гость",
        roleSlug="guest",
        external_id=None,
        email=None,
        faculty_id=None,
        faculty=None,
        department_id=None,
        status_id=None,
        status=None,
    )
    monkeypatch.setattr(
        auth_router, "find_user", AsyncMock(side_effect=[failed, actor, failed, failed])
    )
    application.dependency_overrides[get_db_session] = lambda: AsyncMock()
    try:
        for code in (401, 200, 401, 401, 429):
            assert (await client.post("/api/auth/dev-login?role=guest")).status_code == code
    finally:
        await login_limiter.clear_key("127.0.0.1")


async def test_rate_limiter_isolates_keys(monkeypatch):
    """Separate client IPs should have independent rate-limit counters."""
    from app.core.rate_limiter import RateLimiter

    limiter = RateLimiter(RateLimitRule(max_attempts=2, window_seconds=60))

    # Exhaust key "A"
    await limiter.record("A")
    await limiter.record("A")
    with pytest.raises(TooManyRequestsError):
        await limiter.check("A")

    # Key "B" is unaffected
    await limiter.check("B")  # does not raise
    await limiter.clear_key("A")
    await limiter.clear_key("B")
