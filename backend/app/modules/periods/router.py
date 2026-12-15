from fastapi import APIRouter, HTTPException

from app.api.common import editable, manager, page, record, staff
from app.db.queries import one, rows
from app.modules.periods.models import Semester
from app.modules.periods.schemas import ReportPolicyUpdate, TestingPeriodCreate
from app.modules.periods.service import calendar
from app.modules.testing.service import checks
from app.modules.users.identity import Actor, Session

router = APIRouter()


@router.get("/periods")
async def periods(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    staff(actor)
    return page(list((await calendar(db)).values()), offset, limit)


@router.post("/periods")
@router.put("/periods/{pid}")
async def save_period(data: TestingPeriodCreate, db: Session, actor: Actor, pid: int | None = None):
    manager(actor)
    if data.status == "CLOSED":
        raise HTTPException(409, "Используйте закрытие периода")
    if pid is not None:
        await editable(db, pid, planning=True)
        semester = await db.get(Semester, pid, with_for_update=True)
    else:
        semester = Semester()
        db.add(semester)
    semester.semester_year = data.start_date.year
    semester.semester_part = 3 - data.semester
    semester.year_part = data.semester
    await db.flush()
    pid = semester.id
    await record(db, actor, "py.period", "semester", pid, data.model_dump(mode="json"))
    await db.commit()
    return dict(id=pid, **data.model_dump())


@router.patch("/periods/{pid}/report-policy")
async def policy(pid: int, data: ReportPolicyUpdate, db: Session, actor: Actor):
    manager(actor)
    await editable(db, pid, planning=True)
    item = (await calendar(db))[pid]
    item.update(data.model_dump())
    await record(db, actor, "py.period", "semester", pid, item)
    await db.commit()
    return item


@router.delete("/periods/{pid}")
async def delete_period(pid: int, db: Session, actor: Actor):
    manager(actor)
    await editable(db, pid, planning=True)
    if (await calendar(db))[pid]["status"] != "DRAFT" or await rows(
        db, "SELECT id FROM testing WHERE semester_id=:i LIMIT 1", i=pid
    ):
        raise HTTPException(409, "Удалить можно только пустой черновик")
    from app.modules.catalog.management import remove

    await remove(db, actor, "semesters", pid)


@router.get("/periods/{pid}/closure-summary")
async def summary(pid: int, db: Session, actor: Actor):
    manager(actor)
    s = (await calendar(db)).get(pid)
    if not s:
        raise HTTPException(404, "Нет семестра")
    tests = [r for r in await checks(db, actor, pid) if r["status"] != "CANCELLED"]
    pending = []
    counts = [0, 0, 0]
    for r in tests:
        reasons = []
        for i, (fail, code) in enumerate(
            [
                (r["status"] != "COMPLETED", "RESULTS_INCOMPLETE"),
                (r["electronic_status"] != "APPROVED", "ELECTRONIC_NOT_APPROVED"),
                (r["paper_status"] not in {"APPROVED", "NOT_REQUIRED"}, "PAPER_NOT_APPROVED"),
            ]
        ):
            if fail:
                reasons.append(code)
                counts[i] += 1
        if reasons:
            pending.append(
                dict(
                    knowledge_test_id=r["id"],
                    group_name=r["group_name"],
                    discipline_name=r["discipline_name"],
                    reasons=reasons,
                )
            )
    return dict(
        period_id=pid,
        period_name=s["name"],
        period_status=s["status"],
        paper_reports_required=s["paper_reports_required"],
        total_checks=len(tests),
        complete_checks=len(tests) - len(pending),
        results_pending=counts[0],
        electronic_pending=counts[1],
        paper_pending=counts[2],
        pending_checks=pending,
    )


@router.post("/periods/{pid}/close")
async def close(pid: int, db: Session, actor: Actor):
    manager(actor)
    await one(db, "SELECT id FROM semesters WHERE id=:i FOR UPDATE", i=pid)
    state = await summary(pid, db, actor)
    if state["period_status"] != "OPEN" or state["pending_checks"]:
        raise HTTPException(409, "Нельзя закрыть семестр")
    await record(db, actor, "semester.close", "semester", pid)
    await db.commit()
    return (await calendar(db))[pid]
