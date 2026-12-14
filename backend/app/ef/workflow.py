from collections import defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException

from app.core.time import MOSCOW
from app.db.queries import execute, one, rows
from app.ef.catalog import CHAIR, GROUPS, calendar
from app.ef.common import editable, latest, manager, page, record, staff
from app.ef.identity import MANAGER_ROLES, Actor, Session, require_role
from app.modules.groups.recommendation_schemas import RecommendationSave
from app.modules.results.assessment import assessment_type
from app.modules.testing.schemas import AgreementSave, AssignmentsSave, ParticipationSave

router = APIRouter()
PLANNERS = MANAGER_ROLES | {"hod", "department_responsible"}


async def checks(db, actor, period=None, tid=None, rid=None):
    staff(actor)
    where = ["t.discipline_id IS NOT NULL"]
    params = {}
    for col, value in (("semester_id", period), ("id", tid), ("report_id", rid)):
        if value is not None:
            where.append(f"t.{col}=:{col}")
            params[col] = value
    if not actor.has_role(MANAGER_ROLES):
        if actor.has_role({"teacher"}):
            where.append(
                "EXISTS(SELECT 1 FROM testing_teacher_approval x WHERE x.testing_id=t.id AND x.teacher_id=:uid)"
            )
            params["uid"] = actor.id
        elif actor.has_role({"hod"}):
            where.append("p.department_id=:dep")
            params["dep"] = actor.department_id
        else:
            where.append("f.id=:fac")
            params["fac"] = actor.faculty_id
    periods = await calendar(db)
    extra = await latest(db, "py.report")
    data = await rows(
        db,
        """SELECT t.id,t.id knowledge_test_id,t.semester_id period_id,t.group_id,t.discipline_id,
      g.group_number group_name,d.name discipline_name,p.name program_name,p.cypher_of_the_direction program_code,
      dep.name department_name,dep.id chair,f.id faculty_id,f.faculty_name,t.report_id,r.teacher_id,u.name teacher_name,
      t.status,t.room,t.selection_period_start start_date,t.selection_period_end end_date,
      DATE_SUB(TIMESTAMP(DATE(t.scheduled_date),COALESCE(t.scheduled_time,TIME(t.scheduled_date))),INTERVAL 3 HOUR) scheduled_at,
      r.status review_status,r.review_comment electronic_comment,r.done_in_paper_form paper,r.file_path,r.assessment_type,
      (SELECT COUNT(*) FROM students s WHERE s.group_id=t.group_id) total_students,
      (SELECT COUNT(*) FROM testing_student_results sr WHERE sr.testing_id=t.id) participated_students,
      a.teacher_id assigned,a.status approval,a.comment,assigned_user.name assigned_teacher_name
    FROM testing t JOIN study_groups g ON g.id=t.group_id JOIN disciplines d ON d.id=t.discipline_id
    LEFT JOIN study_programs p ON p.id=g.study_program_id LEFT JOIN departments dep ON dep.id=p.department_id
    LEFT JOIN faculties f ON f.id=dep.faculty_id LEFT JOIN reports r ON r.id=t.report_id
    LEFT JOIN users u ON u.id=r.teacher_id LEFT JOIN testing_teacher_approval a ON a.testing_id=t.id
    LEFT JOIN users assigned_user ON assigned_user.id=a.teacher_id
    WHERE """
        + " AND ".join(where)
        + " ORDER BY t.id,a.teacher_id",
        **params,
    )
    result = {}
    for r in data:
        if r["period_id"] not in periods:
            continue
        s = periods[r["period_id"]]
        a = {"approved": "AGREED", "rejected": "REJECTED"}.get(r["approval"], "PROPOSED")
        if r["id"] not in result:
            e = extra.get(r["report_id"], {})
            electronic = {
                "Signed": "APPROVED",
                "Rejected": "REJECTED",
                "Returned": "REJECTED",
                "Pending": "SUBMITTED",
            }.get(r["review_status"], "DRAFT" if r["report_id"] else "MISSING")
            paper = (
                "APPROVED"
                if r["paper"]
                else e.get("paper_status", "MISSING")
                if s["paper_reports_required"]
                else "NOT_REQUIRED"
            )
            status = {
                "completed": "COMPLETED",
                "inprogress": "IN_PROGRESS",
                "cancelled": "CANCELLED",
                "canceled": "CANCELLED",
            }.get((r["status"] or "").lower(), "PLANNED")
            pct = (
                100 * r["participated_students"] / r["total_students"] if r["total_students"] else 0
            )
            result[r["id"]] = dict(
                r,
                assignments=[],
                status=status,
                teacher_id=r["teacher_id"] or r["assigned"],
                assessment_type=assessment_type(r["assessment_type"]),
                period_name=s["name"],
                period_status=s["status"],
                department_id=r["chair"] + CHAIR if r["chair"] else None,
                electronic_status=electronic,
                paper_status=paper,
                paper_reports_required=s["paper_reports_required"],
                paper_comment=e.get("paper_comment"),
                previous_teacher_name=e.get("previous_teacher_name"),
                agreement_status=a,
                agreement_comment=r["comment"],
                final_status="COMPLETE"
                if electronic == "APPROVED" and paper in {"APPROVED", "NOT_REQUIRED"}
                else "PENDING",
                has_file=bool(r["file_path"]),
                participation_percentage=round(pct, 1),
                at_least_half_participated=pct >= 50,
                stage="Завершено"
                if status == "COMPLETED"
                else "Проверка"
                if r["scheduled_at"]
                else "Назначение даты",
            )
        if r["assigned"]:
            result[r["id"]]["assignments"].append(
                dict(
                    id=r["assigned"],
                    teacher_id=r["assigned"],
                    teacher_name=r["assigned_teacher_name"],
                    start_date=r["start_date"],
                    end_date=r["end_date"],
                    scheduled_at=r["scheduled_at"],
                    agreement_status=a,
                    agreement_comment=r["comment"],
                )
            )
    return list(result.values())


async def check(db, actor, **where):
    items = await checks(db, actor, **where)
    if not items:
        raise HTTPException(404, "Проверка не найдена")
    return items[0]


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
            r
            for r in await checks(db, actor, period_id)
            if r["status"] != "CANCELLED"
            and all(v is None or r[k] == v for k, v in filters.items())
        ],
        offset,
        limit,
    )


@router.get("/administration/checks")
async def admin_checks(
    db: Session,
    actor: Actor,
    period_id: int | None = None,
    faculty_id: int | None = None,
    department_id: int | None = None,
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
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Дата начала периода не может быть позже даты окончания")
    return page(
        [
            r
            for r in await checks(db, actor, period_id)
            if (faculty_id is None or r["faculty_id"] == faculty_id)
            and (department_id is None or r["chair"] == department_id)
            and (
                date_from is None
                or (r["scheduled_at"] and str(r["scheduled_at"])[:10] >= date_from.isoformat())
            )
            and (
                date_to is None
                or (r["scheduled_at"] and str(r["scheduled_at"])[:10] <= date_to.isoformat())
            )
            and (not status or r["status"] == status)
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


@router.get("/administration/checks/{tid}")
async def admin_check(tid: int, db: Session, actor: Actor):
    manager(actor)
    return await check(db, actor, tid=tid)


@router.get("/dashboard")
async def dashboard(period_id: int, db: Session, actor: Actor):
    by = defaultdict(list)
    for r in await checks(db, actor, period_id):
        if r["status"] != "CANCELLED":
            by[r["faculty_id"]].append(r)
    result = []
    for i, tests in by.items():

        def count(key, value):
            return sum(r[key] == value for r in tests)

        groups = len({r["group_id"] for r in tests})
        result.append(
            dict(
                id=i,
                name=tests[0]["faculty_name"],
                groups=dict(required=groups, actual=groups),
                disciplines=dict(required=2 * groups, actual=len(tests)),
                reports=dict(
                    electronic_submitted=count("electronic_status", "APPROVED"),
                    electronic_with_issues=count("electronic_status", "REJECTED"),
                    paper_submitted=count("paper_status", "APPROVED"),
                    paper_with_issues=count("paper_status", "REJECTED"),
                ),
                all_submitted=count("final_status", "COMPLETE") == len(tests),
            )
        )
    return dict(departments=result)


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


def scope(actor, r):
    require_role(actor, PLANNERS)
    if not actor.has_role(MANAGER_ROLES) and not (
        actor.has_role({"hod"})
        and actor.department_id
        and r["department_id"] == CHAIR + actor.department_id
        or actor.has_role({"department_responsible"})
        and actor.faculty_id
        and actor.faculty_id == r["faculty_id"]
    ):
        raise HTTPException(403, "Другое подразделение")


@router.get("/workflow/eligible-groups")
async def eligible(period_id: int, db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    require_role(actor, PLANNERS)
    groups = await rows(db, GROUPS, base=CHAIR)
    return page(
        [
            g
            for g in groups
            if actor.has_role(MANAGER_ROLES)
            or actor.has_role({"hod"})
            and actor.department_id
            and g["department_id"] == CHAIR + actor.department_id
            or actor.has_role({"department_responsible"})
            and actor.faculty_id
            and g["faculty_id"] == actor.faculty_id
        ],
        offset,
        limit,
    )


@router.put("/workflow/participation")
async def participation(data: ParticipationSave, db: Session, actor: Actor):
    await editable(db, data.period_id)
    g = await one(
        db,
        """SELECT p.id program,p.department_id+:base department_id,d.faculty_id FROM study_groups g JOIN study_programs p ON p.id=g.study_program_id JOIN departments d ON d.id=p.department_id WHERE g.id=:id FOR UPDATE OF g""",
        id=data.group_id,
        base=CHAIR,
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
    for d in set(data.discipline_ids) - {t["discipline_id"] for t in existing}:
        await execute(
            db,
            "INSERT INTO testing(group_id,semester_id,discipline_id,status) VALUES(:g,:s,:d,'Planned')",
            **key,
            d=d,
        )
    await record(db, actor, "group.participation", "group", data.group_id, data.model_dump())
    await db.commit()
    return data


async def mutable(db, actor, tid):
    r = await check(db, actor, tid=tid)
    await editable(db, r["period_id"])
    await one(db, "SELECT id FROM testing WHERE id=:i FOR UPDATE", i=tid)
    if r["status"] in {"CANCELLED", "COMPLETED"} or r["has_file"]:
        raise HTTPException(409, "Изменение проверки недоступно")
    return r


@router.put("/workflow/testing/{tid}/assignments")
async def assign(tid: int, data: AssignmentsSave, db: Session, actor: Actor):
    r = await mutable(db, actor, tid)
    scope(actor, r)
    from app.ef.administration import people

    if not set(data.teacher_ids) <= {
        u["id"] for u in await people(db) if u["role"] == "TEACHER" and u["is_active"]
    }:
        raise HTTPException(422, "Проверьте преподавателей")
    await execute(db, "DELETE FROM testing_teacher_approval WHERE testing_id=:i", i=tid)
    for uid in data.teacher_ids:
        await execute(
            db,
            "INSERT INTO testing_teacher_approval(testing_id,teacher_id,status) VALUES(:i,:u,'pending')",
            i=tid,
            u=uid,
        )
    await execute(
        db,
        "UPDATE testing SET scheduled_date=NULL,scheduled_time=NULL,scheduled_pair=NULL,room=:r,selection_period_start=:a,selection_period_end=:b,is_in_person=1 WHERE id=:i",
        i=tid,
        r=data.room,
        a=data.start_date,
        b=data.end_date,
    )
    if r["report_id"]:
        await execute(
            db,
            "UPDATE reports SET teacher_id=:u WHERE id=:r",
            u=data.teacher_ids[0],
            r=r["report_id"],
        )
    await record(db, actor, "testing.assign", "testing", tid, data.model_dump())
    await db.commit()
    return await check(db, actor, tid=tid)


@router.put("/workflow/testing/{tid}/agreement")
async def agree(tid: int, data: AgreementSave, db: Session, actor: Actor):
    require_role(actor, {"teacher"})
    r = await mutable(db, actor, tid)
    previous = r["scheduled_at"] + timedelta(hours=3) if r["scheduled_at"] else None
    dt = data.scheduled_at or previous
    if dt and dt.tzinfo:
        dt = dt.astimezone(MOSCOW).replace(tzinfo=None)
    if data.approved and (
        not dt
        or r["start_date"]
        and dt.date() < r["start_date"]
        or r["end_date"]
        and dt.date() > r["end_date"]
    ):
        raise HTTPException(422, "Выберите время в назначенном интервале")
    if not data.approved and not data.comment:
        raise HTTPException(422, "Укажите причину отказа")
    if data.approved:
        if dt != previous:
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
    await record(db, actor, "testing.agreement", "testing", tid, data.model_dump())
    await db.commit()
    return await check(db, actor, tid=tid)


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
):
    manager(actor)
    periods = await calendar(db)
    selected = [
        i
        for i, s in periods.items()
        if (not academic_year or s["academic_year"] == academic_year)
        and (not semester or s["semester"] == semester)
    ]
    groups = [
        g
        for g in await rows(db, GROUPS, base=CHAIR)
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
        g.update(
            enrolled_period_ids=selected, recommendations=recs[g["id"]], testings=tests[g["id"]]
        )
    return page(groups, offset, limit)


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
