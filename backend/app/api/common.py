import json

from fastapi import HTTPException

from app.db.queries import audit, ensure_open, one, rows
from app.modules.users.identity import MANAGER_ROLES, require_role


def staff(actor):
    require_role(actor, MANAGER_ROLES | {"hod", "teacher", "rod", "department_responsible"})


def manager(actor):
    require_role(actor, MANAGER_ROLES)


def page(items, offset=0, limit=100):
    if offset < 0 or limit < 1:
        raise HTTPException(422, "Проверьте параметры страницы")
    return dict(
        items=items[offset : offset + min(100, limit)],
        total=len(items),
        offset=offset,
        limit=min(100, limit),
    )


async def record(db, actor, action, entity, key, data=None):
    await audit(
        db,
        actor,
        action,
        entity,
        key,
        following=json.dumps(data, ensure_ascii=False, default=str) if data is not None else None,
    )


async def latest(db, action):
    result = await rows(
        db,
        """SELECT a.entity_id,a.new_state FROM audit_logs a JOIN
        (SELECT MAX(id) id FROM audit_logs WHERE action=:action GROUP BY entity_id) last_event ON a.id=last_event.id""",
        action=action,
    )
    return {
        int(r["entity_id"]): json.loads(r["new_state"])
        for r in result
        if r["entity_id"].isdigit() and r["new_state"]
    }


async def editable(db, sid, *, planning=False):
    await one(db, "SELECT id FROM semesters WHERE id=:sid FOR SHARE", sid=sid)
    await ensure_open(db, sid)
    if not planning:
        from app.core.time import moscow_today
        from app.modules.periods.service import calendar

        s = (await calendar(db))[sid]
        if s["status"] != "OPEN" or not str(s["start_date"]) <= str(moscow_today()) <= str(
            s["end_date"]
        ):
            raise HTTPException(409, "Редактирование семестра закрыто")
