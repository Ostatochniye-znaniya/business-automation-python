from collections import defaultdict

from fastapi import APIRouter, HTTPException

from app.api.common import editable, manager, page, record
from app.core.time import moscow_today
from app.db.queries import execute, one, rows
from app.modules.groups.recommendation_schemas import RecommendationSave
from app.modules.groups.schemas import CourseSave
from app.modules.groups.service import group_course, group_rows
from app.modules.periods.service import calendar
from app.modules.testing.service import checks
from app.modules.users.identity import Actor, Session

router = APIRouter()


@router.get("/groups/testing-overview")
async def group_overview(
    db: Session,
    actor: Actor,
    offset: int = 0,
    limit: int = 100,
    faculty_id: int | None = None,
    study_program_id: int | None = None,
    academic_year: str | None = None,
    semester: int | None = None,
    period_id: int | None = None,
):
    manager(actor)
    periods = await calendar(db)
    selected = [
        i
        for i, s in periods.items()
        if (not academic_year or s["academic_year"] == academic_year)
        and (not semester or s["semester"] == semester)
    ]
    if period_id is None and len(selected) == 1:
        period_id = selected[0]
    if period_id is not None and period_id not in periods:
        raise HTTPException(404, "Семестр не найден")
    course_year = academic_year if selected else None
    overrides = {}
    if period_id is not None:
        course_year = periods[period_id]["academic_year"]
        overrides = {
            row["group_id"]: row["course"]
            for row in await rows(
                db,
                "SELECT group_id,course FROM group_course_overrides WHERE semester_id=:sid",
                sid=period_id,
            )
        }
    groups = [
        g
        for g in await group_rows(db)
        if (not faculty_id or g["faculty_id"] == faculty_id)
        and (not study_program_id or g["study_program_id"] == study_program_id)
    ]
    tests = defaultdict(list)
    for r in await checks(db, actor):
        if r["period_id"] in selected:
            tests[r["group_id"]].append(
                {k: r[k] for k in ("period_id", "discipline_name", "status", "scheduled_at")}
            )
    recs = defaultdict(list)
    for r in await rows(
        db, "SELECT id version,semester_id period_id,study_group_id gid FROM recommendation_history"
    ):
        recs[r["gid"]].append(
            dict(period_id=r["period_id"], version=r["version"], recommended=True)
        )
    for g in groups:
        override = overrides.get(g["id"])
        g.update(
            course_period_id=period_id,
            course_overridden=override is not None,
            course=override
            if override is not None
            else group_course(g["admission_year"], course_year),
            enrolled_period_ids=selected,
            recommendations=recs[g["id"]],
            testings=tests[g["id"]],
        )
    return page(groups, offset, limit)


@router.put("/groups/{group_id}/course")
async def save_course(group_id: int, data: CourseSave, db: Session, actor: Actor):
    """Set a semester-specific course or restore automatic calculation with null."""
    manager(actor)
    await editable(db, data.period_id, planning=True)
    period = (await calendar(db))[data.period_id]
    if period["status"] == "CLOSED" or period["end_date"] < moscow_today():
        raise HTTPException(409, "Семестр закрыт")
    await one(db, "SELECT id FROM study_groups WHERE id=:g AND is_active=1 FOR UPDATE", g=group_id)
    key = dict(g=group_id, s=data.period_id)
    if data.course is None:
        await execute(
            db, "DELETE FROM group_course_overrides WHERE group_id=:g AND semester_id=:s", **key
        )
    else:
        await execute(
            db,
            """INSERT INTO group_course_overrides(group_id,semester_id,course)
            VALUES(:g,:s,:course) ON DUPLICATE KEY UPDATE course=:course""",
            **key,
            course=data.course,
        )
    await record(db, actor, "py.course", "group", group_id, data.model_dump())
    await db.commit()
    return data


@router.put("/recommendations")
async def recommendations(data: RecommendationSave, db: Session, actor: Actor):
    manager(actor)
    await one(db, "SELECT id FROM testing_planning_state WHERE id=1 FOR UPDATE")
    for x in data.changes:
        await editable(db, x.period_id, planning=True)
        p = dict(s=x.period_id, g=x.group_id)
        current = await rows(
            db,
            "SELECT id FROM recommendation_history WHERE semester_id=:s AND study_group_id=:g FOR UPDATE",
            **p,
        )
        if (current[0]["id"] if current else 0) != x.expected_version:
            raise HTTPException(409, "План уже изменён")
        if x.recommended and not current:
            await execute(
                db,
                "INSERT INTO recommendation_history(study_group_id,semester_id,user_id) VALUES(:g,:s,:u)",
                **p,
                u=actor.id,
            )
        elif not x.recommended and current:
            await execute(
                db, "DELETE FROM recommendation_history WHERE id=:id", id=current[0]["id"]
            )
        await record(db, actor, "py.recommendation", "group", x.group_id, x.model_dump())
    await execute(db, "UPDATE testing_planning_state SET version=version+1 WHERE id=1")
    await db.commit()
    return data.changes


@router.get("/recommendations/history")
async def history(group_id: int, db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    import json

    manager(actor)
    periods = await calendar(db)
    events = await rows(
        db,
        "SELECT actor_name changed_by_name,created_at changed_at,new_state FROM audit_logs WHERE entity_id=:i AND action='py.recommendation' ORDER BY id DESC",
        i=str(group_id),
    )
    for e in events:
        data = json.loads(e.pop("new_state"))
        e.update(
            period_name=periods.get(data["period_id"], {}).get("name", "—"),
            recommended=data["recommended"],
        )
    return page(events, offset, limit)
