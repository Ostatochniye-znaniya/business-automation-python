"""In-memory rate limiter for login endpoints.

Tracks failed login attempts per client IP and enforces a configurable
window-based limit to mitigate brute-force attacks.
"""

import asyncio
import logging
import time
from collections.abc import Iterable

from app.core.exceptions import TooManyRequestsError

logger = logging.getLogger(__name__)


class RateLimitRule:
    """A sliding-window rate-limit rule."""

    __slots__ = ("max_attempts", "window_seconds")

    def __init__(self, max_attempts: int, window_seconds: int) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds

    def __repr__(self) -> str:
        return f"{self.max_attempts}/{self.window_seconds}s"


class RateLimiter:
    """Fixed-counter-per-window rate limiter.

    Stores one monotonic-timestamp list per client key (typically IP).
    Old entries are trimmed on every check.  Thread-safe for async use
    via an ``asyncio.Lock``.
    """

    def __init__(self, rule: RateLimitRule | None = None) -> None:
        self.rule = rule or RateLimitRule(max_attempts=10, window_seconds=300)
        self._store: dict[str, list[float]] = {}
        self._lock = asyncio.Lock()

    async def check(self, key: str) -> None:
        """Raise ``TooManyRequestsError`` if *key* has exceeded the limit."""
        now = time.monotonic()
        async with self._lock:
            timestamps = self._store.get(key, [])
            # Drop entries outside the window
            cutoff = now - self.rule.window_seconds
            alive = [t for t in timestamps if t > cutoff]

            if len(alive) >= self.rule.max_attempts:
                logger.warning("Rate limit hit for key=%s (%d/%d)", key, len(alive), self.rule.max_attempts)
                raise TooManyRequestsError(
                    f"Слишком много попыток входа. Повторите через {self.rule.window_seconds // 60} мин."
                )

            self._store[key] = alive

    async def record(self, key: str) -> None:
        """Record a failed attempt for *key*."""
        now = time.monotonic()
        async with self._lock:
            timestamps = self._store.get(key, [])
            cutoff = now - self.rule.window_seconds
            alive = [t for t in timestamps if t > cutoff]
            alive.append(now)
            self._store[key] = alive

    async def clear_key(self, key: str) -> None:
        """Remove all records for *key* (e.g. on successful login)."""
        async with self._lock:
            self._store.pop(key, None)

    @property
    def active_keys(self) -> Iterable[str]:
        return self._store.keys()


# Module-level singleton so all services share the same counter.
login_limiter = RateLimiter()