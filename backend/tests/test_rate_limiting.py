"""Tests for rate limiting and brute-force protection on auth endpoints."""

import pytest

from app.core.exceptions import TooManyRequestsError
from app.core.rate_limiter import RateLimitRule, login_limiter
from app.modules.users.models import User


async def test_too_many_requests_error_maps_to_429(client, application):
    """TooManyRequestsError should produce an HTTP 429 response via the exception handler."""

    @application.get("/test-429")
    async def fail():
        raise TooManyRequestsError("Too fast")

    response = await client.get("/test-429")
    assert response.status_code == 429
    assert response.json() == {"detail": "Too fast"}


async def test_rate_limiter_blocks_after_max_attempts(client, db_session, monkeypatch):
    """After N failed logins the same IP receives 429 Too Many Requests."""
    # Create a valid user so the test can distinguish "user not found" from rate limit
    db_session.add(User(id=100, full_name="Rate Limit Test", is_active=True))
    await db_session.commit()

    monkeypatch.setattr("app.modules.users.auth_service.FAILURE_DELAY_SECONDS", 0)
    # Override limit to a tiny value for the test
    monkeypatch.setattr(login_limiter, "rule", RateLimitRule(max_attempts=3, window_seconds=60))
    # Ensure a clean slate for the testserver IP
    await login_limiter.clear_key("testserver")

    # 3 failed attempts — each returns 403
    for _ in range(3):
        response = await client.post("/api/auth/dev-login", json={"user_id": 999})
        assert response.status_code == 403, f"Expected 403, got {response.status_code}: {response.text}"

    # 4th attempt exceeds the limit → 429
    response = await client.post("/api/auth/dev-login", json={"user_id": 999})
    assert response.status_code == 429, f"Expected 429, got {response.status_code}: {response.text}"
    assert "Слишком много попыток" in response.json()["detail"]

    # Clean up
    await login_limiter.clear_key("testserver")


async def test_successful_login_resets_rate_limit_counter(client, db_session, monkeypatch):
    """A successful login should clear the rate-limit bucket for that IP."""
    db_session.add(User(id=101, full_name="Successful User", is_active=True))
    await db_session.commit()

    monkeypatch.setattr("app.modules.users.auth_service.FAILURE_DELAY_SECONDS", 0)
    monkeypatch.setattr(login_limiter, "rule", RateLimitRule(max_attempts=2, window_seconds=60))
    await login_limiter.clear_key("testserver")
    await login_limiter.clear_key("127.0.0.1")

    # One failed attempt
    response = await client.post("/api/auth/dev-login", json={"user_id": 999})
    assert response.status_code == 403

    # Successful login (user_id=101 exists) — resets the counter
    response = await client.post("/api/auth/dev-login", json={"user_id": 101})
    assert response.status_code == 200, response.text

    # Now fail again — should still work because counter was reset
    response = await client.post("/api/auth/dev-login", json={"user_id": 999})
    assert response.status_code == 403

    await login_limiter.clear_key("testserver")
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