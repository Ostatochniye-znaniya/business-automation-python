from datetime import date, datetime, time

from fastapi import HTTPException
from sqlalchemy import bindparam, text

from app.api.common import latest, staff
from app.db.queries import rows
from app.modules.departments.units import department_id as parse_department_id
from app.modules.departments.units import department_key
from app.modules.orders.service import order_calendar
from app.modules.periods.service import calendar
from app.modules.results.assessment import assessment_type
from app.modules.users.identity import DEAN_ROLES, MANAGER_ROLES, require_role

PLANNERS = MANAGER_ROLES | {"hod", "department_responsible"}


async def validate_testing_dates(db, period_id: int, start: date, end: date | None = None):
    order = await order_calendar(db, period_id)
    first, last = order.testing_start_date, order.testing_end_date
    if not first or not last or first > last:
        raise HTTPException(409, "Сроки тестирования не утверждены")
    if not first <= start <= (end or start) <= last:
        raise HTTPException(
            422,
            f"Тестирование разрешено с {first:%d.%m.%Y} по {last:%d.%m.%Y} включительно (Москва)",
        )


async def check_collision(db, test, teacher_ids: list[int], scheduled: datetime):
    query = text(
        """SELECT t.id FROM testing t
        LEFT JOIN testing_teacher_approval a ON a.testing_id=t.id
        LEFT JOIN reports r ON r.id=t.report_id
        WHERE t.id<>:tid AND COALESCE(t.status, '') NOT IN ('Cancelled','Canceled')
          AND DATE(t.scheduled_date)=DATE(:dt)
          AND COALESCE(t.scheduled_time,TIME(t.scheduled_date))=TIME(:dt)
          AND (t.group_id=:gid OR COALESCE(a.teacher_id,r.teacher_id) IN :teachers)
        LIMIT 1"""
    ).bindparams(bindparam("teachers", expanding=True))
    collision = await db.scalar(
        query,
        dict(tid=test["id"], gid=test["group_id"], dt=scheduled, teachers=teacher_ids),
    )
    if collision:
        raise HTTPException(409, "У группы или преподавателя уже есть проверка в это время")


async def checks(
    db,
    actor,
    period=None,
    tid=None,
    rid=None,
    *,
    faculty_id: int | None = None,
    department_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
):
    staff(actor)
    where = ["t.discipline_id IS NOT NULL"]
    params = {}
    for col, value in (("semester_id", period), ("id", tid), ("report_id", rid)):
        if value is not None:
            where.append(f"t.{col}=:{col}")
            params[col] = value
    if faculty_id is not None:
        where.append("f.id=:faculty_id")
        params["faculty_id"] = faculty_id
    if department_id is not None:
        chair_id = parse_department_id(department_id)
        if chair_id is None:
            raise HTTPException(422, "Выберите кафедру из справочника")
        where.append("dep.id=:chair_id")
        params["chair_id"] = chair_id
    # The database stores Moscow wall time. Apply both bounds before conversion to UTC.
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Дата начала периода не может быть позже даты окончания")
    if date_from is not None:
        where.append("t.scheduled_date>=:date_from")
        params["date_from"] = date_from
    if date_to is not None:
        where.append("t.scheduled_date<=:date_to")
        params["date_to"] = datetime.combine(date_to, time.max)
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
    return await _load_checks(db, where, params)


def dashboard_scope(actor) -> tuple[int | None, int | None]:
    # Statistics follow the widest organizational role, independent of teacher assignments.
    staff(actor)
    if actor.has_role(MANAGER_ROLES):
        return None, None
    if actor.has_role(DEAN_ROLES):
        if actor.faculty_id is None:
            raise HTTPException(403, "Не определён факультет пользователя")
        return actor.faculty_id, None
    if actor.department_id is None:
        raise HTTPException(403, "Не определена кафедра пользователя")
    return None, actor.department_id


async def dashboard_checks(db, actor, period_id):
    faculty, department = dashboard_scope(actor)
    where = ["t.discipline_id IS NOT NULL", "t.semester_id=:period"]
    params = {"period": period_id}
    if faculty is not None:
        where.append("f.id=:faculty")
        params["faculty"] = faculty
    if department is not None:
        where.append("dep.id=:department")
        params["department"] = department
    return await _load_checks(db, where, params), department is not None


async def _load_checks(db, where, params):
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
                department_id=department_key(r["chair"]),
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


def scope(actor, r):
    require_role(actor, PLANNERS)
    if not actor.has_role(MANAGER_ROLES) and not (
        actor.has_role({"hod"})
        and actor.department_id
        and r["chair"] == actor.department_id
        or actor.has_role({"department_responsible"})
        and actor.faculty_id
        and actor.faculty_id == r["faculty_id"]
    ):
        raise HTTPException(403, "Другое подразделение")
