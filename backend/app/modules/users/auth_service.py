import asyncio
import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import ForbiddenError, TooManyRequestsError
from app.core.rate_limiter import login_limiter
from app.modules.users.models import DevSession, User

logger = logging.getLogger(__name__)

FAILURE_DELAY_SECONDS = 1


class AuthService:
    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def require_development(settings: Settings) -> None:
        if settings.APP_ENV not in {"development", "test"}:
            raise ForbiddenError("Локальный вход отключён в production")

    async def development_users(self, settings: Settings) -> list[User]:
        self.require_development(settings)
        return list(
            (
                await self.session.scalars(
                    select(User).where(User.is_active.is_(True)).order_by(User.full_name).limit(100)
                )
            ).all()
        )

    async def login(self, user_id: int, settings: Settings, client_ip: str = "unknown") -> tuple[User, str]:
        self.require_development(settings)

        # 1. Rate-limit check before touching the database
        await login_limiter.check(client_ip)

        user = await self.session.get(User, user_id)

        # 2. Fail — record attempt, add delay, log, then raise
        if user is None or not user.is_active:
            await login_limiter.record(client_ip)
            await asyncio.sleep(FAILURE_DELAY_SECONDS)
            logger.warning(
                "Failed login attempt user_id=%s from_ip=%s reason=user_not_found_or_inactive",
                user_id,
                client_ip,
            )
            raise ForbiddenError("Доступ пользователя отключён")

        # 3. Success — clear rate-limit bucket for this IP
        await login_limiter.clear_key(client_ip)

        token = secrets.token_urlsafe(32)
        now = datetime.now(UTC).replace(tzinfo=None)
        await self.session.execute(delete(DevSession).where(DevSession.expires_at < now))
        self.session.add(
            DevSession(
                token_hash=hashlib.sha256(token.encode()).hexdigest(),
                user_id=user.id,
                expires_at=now + timedelta(hours=8),
            )
        )
        await self.session.commit()
        logger.info(
            "Successful login user_id=%s from_ip=%s",
            user_id,
            client_ip,
        )
        return user, token

    async def logout(self, token: str | None) -> None:
        if token:
            await self.session.execute(
                delete(DevSession).where(
                    DevSession.token_hash == hashlib.sha256(token.encode()).hexdigest()
                )
            )
            await self.session.commit()
