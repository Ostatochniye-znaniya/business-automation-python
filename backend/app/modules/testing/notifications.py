from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.api.common import staff
from app.db.queries import execute, one, rows
from app.modules.users.identity import Actor, CurrentUser, Session

router = APIRouter(tags=["notifications"])


def _recipient_scope(actor: CurrentUser) -> tuple[str, dict]:
    clauses = ["recipient_user_id = :uid"]
    params: dict = {"uid": actor.id}
    if actor.has_role({"hod"}) and actor.department_id is not None:
        clauses.append("recipient_department_id = :dep")
        params["dep"] = actor.department_id
    if actor.has_role({"department_responsible"}) and actor.faculty_id is not None:
        clauses.append(
            "recipient_department_id IN (SELECT id FROM departments WHERE faculty_id = :fac)"
        )
        params["fac"] = actor.faculty_id
    return f"({' OR '.join(clauses)})", params


def _serialize_dt(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


async def notify(
    db,
    *,
    type: str,
    title: str,
    message: str,
    testing_id: int | None = None,
    user_id: int | None = None,
    department_id: int | None = None,
) -> None:
    if user_id is None and department_id is None:
        return
    await execute(
        db,
        """INSERT INTO workflow_notifications
        (recipient_user_id, recipient_department_id, testing_id, type, title, message, created_at)
        VALUES (:uid, :dep, :tid, :type, :title, :msg, UTC_TIMESTAMP(6))""",
        uid=user_id,
        dep=department_id,
        tid=testing_id,
        type=type.strip()[:50],
        title=title.strip()[:200],
        msg=message.strip()[:1000],
    )


@router.get("/notifications")
async def list_notifications(
    db: Session,
    actor: Actor,
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=100),
):
    staff(actor)
    where, params = _recipient_scope(actor)
    unread_row = await one(
        db,
        f"SELECT COUNT(*) AS n FROM workflow_notifications WHERE {where} AND read_at IS NULL",
        **params,
    )
    filter_sql = " AND read_at IS NULL" if unread_only else ""
    items = await rows(
        db,
        f"""SELECT id, testing_id, type, title, message, created_at, read_at
        FROM workflow_notifications
        WHERE {where}{filter_sql}
        ORDER BY created_at DESC, id DESC
        LIMIT :limit""",
        **params,
        limit=limit,
    )
    for item in items:
        item["created_at"] = _serialize_dt(item["created_at"])
        item["read_at"] = _serialize_dt(item["read_at"])
    return {"items": items, "unread_count": int(unread_row["n"])}


@router.put("/notifications/read-all", status_code=204)
async def mark_all_read(db: Session, actor: Actor):
    staff(actor)
    where, params = _recipient_scope(actor)
    await execute(
        db,
        f"UPDATE workflow_notifications SET read_at = UTC_TIMESTAMP(6) WHERE read_at IS NULL AND {where}",
        **params,
    )
    await db.commit()


@router.put("/notifications/{notification_id}/read", status_code=204)
async def mark_read(
    notification_id: Annotated[int, Path(gt=0)],
    db: Session,
    actor: Actor,
):
    staff(actor)
    where, params = _recipient_scope(actor)
    await one(
        db,
        f"SELECT id FROM workflow_notifications WHERE id = :nid AND {where}",
        nid=notification_id,
        **params,
    )
    await execute(
        db,
        "UPDATE workflow_notifications SET read_at = COALESCE(read_at, UTC_TIMESTAMP(6)) WHERE id = :nid",
        nid=notification_id,
    )
    await db.commit()


@router.delete("/notifications", status_code=204)
async def clear_notifications(db: Session, actor: Actor):
    staff(actor)
    where, params = _recipient_scope(actor)
    await execute(
        db,
        f"DELETE FROM workflow_notifications WHERE {where}",
        **params,
    )
    await db.commit()


@router.delete("/notifications/{notification_id}", status_code=204)
async def delete_notification(
    notification_id: Annotated[int, Path(gt=0)],
    db: Session,
    actor: Actor,
):
    staff(actor)
    where, params = _recipient_scope(actor)
    await one(
        db,
        f"SELECT id FROM workflow_notifications WHERE id = :nid AND {where}",
        nid=notification_id,
        **params,
    )
    await execute(
        db,
        "DELETE FROM workflow_notifications WHERE id = :nid",
        nid=notification_id,
    )
    await db.commit()
