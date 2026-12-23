from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException

from app.api.common import editable, page, record
from app.core.time import MOSCOW
from app.db.queries import execute, lock_plan, one, rows
from app.modules.departments.units import department_id as chair_id
from app.modules.groups.service import group_rows
from app.modules.testing.notifications import notify
from app.modules.testing.schemas import (
    AgreementBatchSave,
    AgreementSave,
    AssignmentSave,
    AssignmentsBatchSave,
    AssignmentsSave,
    ParticipationBatchRead,
    ParticipationBatchSave,
    ParticipationRead,
    ParticipationSave,
)
from app.modules.testing.service import (
    PLANNERS,
    _load_checks,
    check,
    check_collision,
    checks,
    scope,
    validate_testing_dates,
)
from app.modules.users.identity import MANAGER_ROLES, Actor, Session, require_role

router = APIRouter()


@router.get("/workflow/testing")
@router.get("/testing")
async def testing(
    db: Session, actor: Actor, period_id: int | None = None, offset: int = 0, limit: int = 100
):
    return page(await checks(db, actor, period_id), offset, limit)


@router.get("/reports/overview")
async def overview(
    db: Session,
    actor: Actor,
    period_id: int | None = None,
    offset: int = 0,
    limit: int = 100,
    faculty_id: int | None = None,
    department_id: int | None = None,
    discipline_id: int | None = None,
    electronic_status: str | None = None,
    paper_status: str | None = None,
):
    filters = dict(
        faculty_id=faculty_id,
        department_id=department_id,
        discipline_id=discipline_id,
        electronic_status=electronic_status,
        paper_status=paper_status,
    )
    return page(
        [
            {
                **r,
                "electronic_submitted": r["electronic_status"] == "APPROVED",
                "paper_submitted": (
                    r["paper_status"] == "APPROVED" if r["paper_reports_required"] else None
                ),
                "all_submitted": r["electronic_status"] == "APPROVED"
                and (not r["paper_reports_required"] or r["paper_status"] == "APPROVED"),
            }
            for r in await checks(db, actor, period_id)
            if r["status"] != "CANCELLED"
            and all(v is None or r[k] == v for k, v in filters.items())
        ],
        offset,
        limit,
    )


@router.get("/workflow/eligible-groups")
async def eligible(period_id: int, db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    require_role(actor, PLANNERS)
    groups = await group_rows(db)
    return page(
        [
            g
            for g in groups
            if actor.has_role(MANAGER_ROLES)
            or actor.has_role({"hod"})
            and actor.department_id
            and chair_id(g["department_id"]) == actor.department_id
            or actor.has_role({"department_responsible"})
            and actor.faculty_id
            and g["faculty_id"] == actor.faculty_id
        ],
        offset,
        limit,
    )


@asynccontextmanager
async def batch_item(db, kind, identifier, name_sql):
    """Prefix an error with the record that caused it, hiding names of inaccessible records."""
    try:
        yield
    except HTTPException as exc:
        label, detail = f"{kind} №{identifier}", exc.detail
        if exc.status_code == 404:
            detail = "Запись не найдена"
        elif exc.status_code != 403:
            name = (await one(db, name_sql, id=identifier))["name"]
            label = f"{kind} {name}" if name else label
        raise HTTPException(exc.status_code, f"{label}: {detail}") from exc


def batch_group(db, gid):
    return batch_item(db, "Группа", gid, "SELECT group_number name FROM study_groups WHERE id=:id")


def batch_testing(db, tid):
    return batch_item(
        db,
        "Проверка",
        tid,
        """SELECT CONCAT(g.group_number,' — ',d.name) name FROM testing t
        JOIN study_groups g ON g.id=t.group_id JOIN disciplines d ON d.id=t.discipline_id
        WHERE t.id=:id""",
    )


async def lock_testing(db, ids):
    # Lock every row before the first consistent read: its snapshot must not predate
    # changes committed while the batch was waiting for a lock.
    for tid in sorted(ids):
        await rows(db, "SELECT id FROM testing WHERE id=:i FOR UPDATE", i=tid)


async def batch_result(db, ids):
    # Rights are already checked per record. Reading before commit keeps the batch atomic.
    names = {f"i{n}": tid for n, tid in enumerate(ids)}
    where = [f"t.id IN ({','.join(f':{name}' for name in names)})"]
    found = {r["id"]: r for r in await _load_checks(db, where, names)}
    return {"items": [found[tid] for tid in ids]}


@router.get("/workflow/participation")
async def get_participation(
    group_id: int, period_id: int, db: Session, actor: Actor
) -> ParticipationRead:
    group = await one(
        db,
        """SELECT p.department_id chair,d.faculty_id FROM study_groups g
        JOIN study_programs p ON p.id=g.study_program_id
        JOIN departments d ON d.id=p.department_id WHERE g.id=:id""",
        id=group_id,
    )
    scope(actor, group)
    key = dict(g=group_id, s=period_id)
    decisions = await rows(
        db,
        """SELECT selected_group_id,reason FROM group_participation_decisions
        WHERE recommended_group_id=:g AND semester_id=:s ORDER BY decided_at DESC,id DESC LIMIT 1""",
        **key,
    )
    result = ParticipationRead(group_id=group_id, period_id=period_id, participates=None)
    if decisions:
        result.participates = decisions[0]["selected_group_id"] == group_id
        result.reason = decisions[0]["reason"]
        if result.participates:
            disciplines = await rows(
                db,
                """SELECT discipline_id FROM testing WHERE group_id=:g AND semester_id=:s
                AND discipline_id IS NOT NULL AND LOWER(COALESCE(status,'')) NOT IN ('cancelled','canceled')
                ORDER BY id LIMIT 2""",
                **key,
            )
            result.discipline_ids = [r["discipline_id"] for r in disciplines]
    return result


@router.put("/workflow/participation")
async def participation(data: ParticipationSave, db: Session, actor: Actor):
    await editable(db, data.period_id)
    await _save_participation(db, actor, data)
    await db.commit()
    return data


@router.put("/workflow/participation/batch")
async def participation_batch(
    data: ParticipationBatchSave, db: Session, actor: Actor
) -> ParticipationBatchRead:
    require_role(actor, PLANNERS)
    await editable(db, data.period_id)
    fields = data.model_dump(exclude={"group_ids"})
    items = {gid: ParticipationSave(group_id=gid, **fields) for gid in data.group_ids}
    for gid in sorted(items):
        async with batch_group(db, gid):
            await _save_participation(db, actor, items[gid])
    await db.commit()
    return ParticipationBatchRead(items=list(items.values()))


async def _save_participation(db, actor, data: ParticipationSave):
    g = await one(
        db,
        """SELECT p.id program,p.department_id chair,d.faculty_id FROM study_groups g JOIN study_programs p ON p.id=g.study_program_id JOIN departments d ON d.id=p.department_id WHERE g.id=:id FOR UPDATE OF g""",
        id=data.group_id,
    )
    scope(actor, g)
    key = dict(g=data.group_id, s=data.period_id)
    existing = await rows(
        db, "SELECT * FROM testing WHERE group_id=:g AND semester_id=:s FOR UPDATE", **key
    )
    for t in existing:
        if t["discipline_id"] not in data.discipline_ids and (
            t["report_id"] or t["scheduled_date"] or t["status"] in {"Completed", "InProgress"}
        ):
            raise HTTPException(409, "Нельзя заменить проверку с назначениями или отчётом")
    await execute(
        db,
        """INSERT INTO group_participation_decisions(study_program_id,semester_id,recommended_group_id,selected_group_id,reason,decided_by_user_id,decided_at,course)
        VALUES(:p,:s,:g,:selected,:reason,:u,UTC_TIMESTAMP(6),NULL)""",
        **key,
        p=g["program"],
        selected=data.group_id if data.participates else None,
        reason=data.reason,
        u=actor.id,
    )
    for t in existing:
        if t["discipline_id"] not in data.discipline_ids:
            await execute(db, "DELETE FROM testing WHERE id=:i", i=t["id"])
    for d in data.discipline_ids:
        if any(t["discipline_id"] == d for t in existing):
            continue
        await execute(
            db,
            "INSERT INTO testing(group_id,semester_id,discipline_id,status) VALUES(:g,:s,:d,'Planned')",
            **key,
            d=d,
        )
    await record(db, actor, "group.participation", "group", data.group_id, data.model_dump())


async def mutable(db, actor, tid):
    await lock_plan(db)
    r = await check(db, actor, tid=tid)
    await editable(db, r["period_id"])
    await one(db, "SELECT id FROM testing WHERE id=:i FOR UPDATE", i=tid)
    if r["status"] in {"CANCELLED", "COMPLETED"} or r["has_file"]:
        raise HTTPException(409, "Изменение проверки недоступно")
    return r


def moscow_time(value: datetime) -> datetime:
    if value.tzinfo:
        value = value.astimezone(MOSCOW)
    return value.replace(tzinfo=None, microsecond=0)


@router.put("/workflow/testing/{tid}/assignment")
async def assign(tid: int, data: AssignmentSave, db: Session, actor: Actor):
    return await _save_assignment(tid, data, db, actor)


@router.put("/workflow/testing/{tid}/assignments")
async def save_assignments(tid: int, data: AssignmentsSave, db: Session, actor: Actor):
    return await _save_assignment(tid, data, db, actor)


@router.put("/workflow/testing/assignments/batch")
async def assign_batch(data: AssignmentsBatchSave, db: Session, actor: Actor):
    require_role(actor, PLANNERS)
    await lock_testing(db, data.testing_ids)
    await require_teachers(db, data.teacher_ids)
    item = AssignmentsSave(**data.model_dump(exclude={"testing_ids"}))
    for tid in sorted(data.testing_ids):
        async with batch_testing(db, tid):
            r = await assignable(db, actor, tid)
            await validate_testing_dates(db, r["period_id"], item.start_date, item.end_date)
            await _save_assignments(db, actor, r, item)
    result = await batch_result(db, data.testing_ids)
    await db.commit()
    return result


async def assignable(db, actor, tid):
    r = await mutable(db, actor, tid)
    scope(actor, r)
    return r


async def _save_assignment(tid: int, data: AssignmentSave | AssignmentsSave, db, actor):
    r = await assignable(db, actor, tid)
    if isinstance(data, AssignmentSave):
        scheduled = moscow_time(data.scheduled_at)
        start = end = scheduled.date()
        teacher_ids = [data.teacher_id]
        if len(r["assignments"]) > 1:
            raise HTTPException(409, "Для нескольких преподавателей используйте список назначений")
    else:
        scheduled = None
        start, end = data.start_date, data.end_date
        teacher_ids = data.teacher_ids
    await validate_testing_dates(db, r["period_id"], start, end)
    await require_teachers(db, teacher_ids)
    if scheduled:
        await check_collision(db, r, teacher_ids, scheduled)
    await _save_assignments(db, actor, r, data, scheduled=scheduled, start=start, end=end, teacher_ids=teacher_ids)
    await db.commit()
    return await check(db, actor, tid=tid)


async def require_teachers(db, teacher_ids):
    from app.modules.users.administration import people

    if not set(teacher_ids) <= {
        u["id"] for u in await people(db) if u["role"] == "TEACHER" and u["is_active"]
    }:
        raise HTTPException(422, "Проверьте преподавателей")


async def _save_assignments(
    db,
    actor,
    r,
    data: AssignmentSave | AssignmentsSave,
    *,
    scheduled=None,
    start=None,
    end=None,
    teacher_ids=None,
):
    tid = r["id"]
    if start is None:
        start = data.start_date
    if end is None:
        end = data.end_date
    if teacher_ids is None:
        teacher_ids = data.teacher_ids
    existing_teachers = {
        row["teacher_id"]
        for row in await rows(
            db, "SELECT teacher_id FROM testing_teacher_approval WHERE testing_id=:i", i=tid
        )
    }
    period_changed = r["start_date"] != start or r["end_date"] != end
    room_changed = (r["room"] or "") != data.room
    await execute(db, "DELETE FROM testing_teacher_approval WHERE testing_id=:i", i=tid)
    for uid in teacher_ids:
        await execute(
            db,
            "INSERT INTO testing_teacher_approval(testing_id,teacher_id,status) VALUES(:i,:u,'pending')",
            i=tid,
            u=uid,
        )
    await execute(
        db,
        """UPDATE testing SET scheduled_date=:dt,scheduled_time=TIME(:dt),scheduled_pair=NULL,
        room=:r,selection_period_start=:a,selection_period_end=:b,is_in_person=1 WHERE id=:i""",
        i=tid,
        r=data.room,
        dt=scheduled,
        a=start,
        b=end,
    )
    if r["report_id"]:
        await execute(
            db,
            "UPDATE reports SET teacher_id=:u WHERE id=:r",
            u=teacher_ids[0],
            r=r["report_id"],
        )
    period_text = f"{start:%d.%m.%Y}–{end:%d.%m.%Y}"
    for uid in teacher_ids:
        if uid not in existing_teachers:
            await notify(
                db,
                user_id=uid,
                testing_id=tid,
                type="testing_assigned",
                title="Назначена проверка",
                message=(
                    f"Вам назначена проверка группы {r['group_name']} по дисциплине "
                    f"«{r['discipline_name']}». Период выбора времени: {period_text}, ауд. {data.room}."
                ),
            )
        elif period_changed:
            await notify(
                db,
                user_id=uid,
                testing_id=tid,
                type="testing_period_updated",
                title="Изменился период проверки",
                message=(
                    f"Для проверки группы {r['group_name']} по дисциплине «{r['discipline_name']}» "
                    f"обновлён период выбора времени: {period_text}, ауд. {data.room}."
                ),
            )
        elif room_changed:
            await notify(
                db,
                user_id=uid,
                testing_id=tid,
                type="testing_delivery_changed",
                title="Изменилась аудитория проверки",
                message=(
                    f"Для проверки группы {r['group_name']} по дисциплине «{r['discipline_name']}» "
                    f"указана аудитория {data.room}."
                ),
            )
    await record(db, actor, "testing.assign", "testing", tid, data.model_dump())


@router.put("/workflow/testing/{tid}/agreement")
async def agree(tid: int, data: AgreementSave, db: Session, actor: Actor):
    require_role(actor, {"teacher"})
    await _save_agreement(db, actor, tid, data)
    await db.commit()
    return await check(db, actor, tid=tid)


@router.put("/workflow/testing/agreement/batch")
async def agree_batch(data: AgreementBatchSave, db: Session, actor: Actor):
    require_role(actor, {"teacher"})
    require_comment(data)
    await lock_testing(db, data.testing_ids)
    item = AgreementSave(**data.model_dump(exclude={"testing_ids"}))
    for tid in sorted(data.testing_ids):
        async with batch_testing(db, tid):
            await _save_agreement(db, actor, tid, item)
    result = await batch_result(db, data.testing_ids)
    await db.commit()
    return result


def require_comment(data):
    if not data.approved and not data.comment:
        raise HTTPException(422, "Укажите причину отказа")


async def _save_agreement(db, actor, tid, data: AgreementSave):
    r = await mutable(db, actor, tid)
    require_comment(data)
    if data.approved:
        previous = moscow_time(r["scheduled_at"].replace(tzinfo=UTC)) if r["scheduled_at"] else None
        dt = moscow_time(data.scheduled_at) if data.scheduled_at else previous
        if not dt:
            raise HTTPException(422, "Выберите время в назначенном интервале")
        await validate_testing_dates(db, r["period_id"], dt.date())
        if (r["start_date"] and dt.date() < r["start_date"]) or (
            r["end_date"] and dt.date() > r["end_date"]
        ):
            message = "Выберите время в назначенном интервале"
            if r["start_date"] and r["end_date"]:
                message += f" с {r['start_date']:%d.%m.%Y} по {r['end_date']:%d.%m.%Y} (Москва)"
            raise HTTPException(422, message)
        if dt != previous:
            await check_collision(db, r, [a["teacher_id"] for a in r["assignments"]], dt)
            await execute(
                db,
                "UPDATE testing_teacher_approval SET status='pending',responded_at=NULL WHERE testing_id=:i",
                i=tid,
            )
        await execute(
            db,
            "UPDATE testing SET scheduled_date=:dt,scheduled_time=TIME(:dt) WHERE id=:i",
            i=tid,
            dt=dt,
        )
    await execute(
        db,
        "UPDATE testing_teacher_approval SET status=:a,comment=:c,responded_at=UTC_TIMESTAMP(6) WHERE testing_id=:t AND teacher_id=:u",
        t=tid,
        u=actor.id,
        c=data.comment,
        a="approved" if data.approved else "rejected",
    )
    if not data.approved:
        await notify(
            db,
            department_id=r["chair"],
            testing_id=tid,
            type="testing_rejected",
            title="Преподаватель отклонил время",
            message=(
                f"{actor.full_name} отклонил(а) проверку группы {r['group_name']} "
                f"по дисциплине «{r['discipline_name']}». Причина: {data.comment}"
            ),
        )
    else:
        slot_text = dt.strftime("%d.%m.%Y %H:%M")
        if dt != previous:
            notif_type = "testing_time_selected" if previous is None else "testing_time_changed"
            notif_title = (
                "Преподаватель выбрал время проверки"
                if previous is None
                else "Изменилось время проверки"
            )
            await notify(
                db,
                department_id=r["chair"],
                testing_id=tid,
                type=notif_type,
                title=notif_title,
                message=(
                    f"{actor.full_name} выбрал(а) время проверки группы {r['group_name']} "
                    f"по дисциплине «{r['discipline_name']}»: {slot_text}."
                ),
            )
            for assignment in r["assignments"]:
                other_id = assignment["teacher_id"]
                if other_id != actor.id:
                    await notify(
                        db,
                        user_id=other_id,
                        testing_id=tid,
                        type=notif_type,
                        title=notif_title,
                        message=(
                            f"{actor.full_name} указал(а) время проверки группы {r['group_name']} "
                            f"по дисциплине «{r['discipline_name']}»: {slot_text}. "
                            "Согласуйте назначение."
                        ),
                    )
        else:
            await notify(
                db,
                department_id=r["chair"],
                testing_id=tid,
                type="testing_approved",
                title="Преподаватель подтвердил время",
                message=(
                    f"{actor.full_name} подтвердил(а) время проверки группы {r['group_name']} "
                    f"по дисциплине «{r['discipline_name']}» ({slot_text})."
                ),
            )
    await record(db, actor, "testing.agreement", "testing", tid, data.model_dump())
