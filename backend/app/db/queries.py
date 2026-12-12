"""Small helpers for bound MySQL queries on EF-owned tables."""

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def rows(db: AsyncSession, sql: str, **params):
    result = await db.execute(text(sql), params)
    return [dict(row) for row in result.mappings()]


async def one(db: AsyncSession, sql: str, **params):
    result = (await db.execute(text(sql), params)).mappings().one_or_none()
    if result is None:
        raise HTTPException(404, "Запись не найдена")
    return dict(result)


async def execute(db: AsyncSession, sql: str, **params):
    return await db.execute(text(sql), params)


async def lock_plan(db: AsyncSession):
    # EF seeds this singleton. Acquire it before reading any mutable scheduling data.
    return await one(db, "SELECT * FROM testing_planning_state WHERE id=1 FOR UPDATE")


def semester_position():
    today = datetime.now(timezone(timedelta(hours=3)))
    return 2 * (today.year - (today.month == 1)) + int(not 2 <= today.month <= 7)


async def current_semester(db: AsyncSession):
    return await one(
        db,
        """SELECT * FROM semesters
        WHERE semester_year*2+semester_part-1=:position""",
        position=semester_position(),
    )


def academic_year(year: int, part: int):
    start = year - (part == 1)
    return f"{start}/{start + 1}"


def semester_label(year: int, part: int):
    return f"{year}, {'весенний' if part == 1 else 'осенний'} семестр"


async def audit(db, actor, action, entity, identifier, previous=None, following=None, reason=None):
    await execute(
        db,
        """INSERT INTO audit_logs
        (created_at, actor_user_id, actor_name, actor_role, action, entity_type,
         entity_id, previous_state, new_state, reason)
        VALUES (UTC_TIMESTAMP(6),:uid,:name,:role,:action,:entity,:id,:old,:new,:reason)""",
        uid=actor.id,
        name=actor.full_name,
        role=actor.role,
        action=action,
        entity=entity,
        id=str(identifier),
        old=previous,
        new=following,
        reason=reason,
    )


async def closed(db, semester_id):
    return bool(
        await rows(
            db,
            """SELECT id FROM audit_logs WHERE entity_type='semester'
        AND entity_id=:sid AND action='semester.close' LIMIT 1""",
            sid=str(semester_id),
        )
    )


async def ensure_open(db, semester_id):
    if semester_id is not None and await closed(db, semester_id):
        raise HTTPException(409, "Семестр закрыт")


async def protect_report(db, report_id):
    await lock_plan(db)
    for record in await rows(
        db, "SELECT DISTINCT semester_id FROM testing WHERE report_id=:rid", rid=report_id
    ):
        await ensure_open(db, record["semester_id"])
