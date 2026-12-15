from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.common import manager, page
from app.modules.testing.service import check, checks
from app.modules.users.identity import Actor, Session

router = APIRouter()


@router.get("/administration/checks")
async def admin_checks(
    db: Session,
    actor: Actor,
    period_id: int | None = None,
    faculty_id: Annotated[int | None, Query(gt=0)] = None,
    department_id: Annotated[int | None, Query(gt=0)] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    offset: int = 0,
    limit: int = 10,
    search: str = "",
    status: str = "",
    agreement_status: str = "",
    electronic_status: str = "",
):
    manager(actor)
    return _scheduled_page(
        [
            r
            for r in await checks(
                db,
                actor,
                period_id,
                faculty_id=faculty_id,
                department_id=department_id,
                date_from=date_from,
                date_to=date_to,
            )
            if (not status or r["status"] == status)
            and (
                not agreement_status
                or ("UNSCHEDULED" if not r["scheduled_at"] else r["agreement_status"])
                == agreement_status
            )
            and (not electronic_status or r["electronic_status"] == electronic_status)
            and search.casefold()
            in " ".join(
                r[k] or ""
                for k in (
                    "group_name",
                    "discipline_name",
                    "teacher_name",
                    "department_name",
                    "room",
                )
            ).casefold()
        ],
        offset,
        limit,
    )


def _scheduled_page(records, offset, limit):
    # Keep unscheduled checks first and page boundaries stable for equal start times.
    records.sort(key=lambda row: (row["scheduled_at"] is not None, row["scheduled_at"], row["id"]))
    return page(records, offset, limit)


@router.get("/administration/checks/{tid}")
async def admin_check(tid: int, db: Session, actor: Actor):
    manager(actor)
    return await check(db, actor, tid=tid)
