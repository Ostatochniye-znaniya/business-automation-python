from datetime import date

from fastapi import APIRouter, HTTPException

from app.db.queries import academic_year, execute, rows, semester_label, semester_position
from app.ef.common import editable, latest, manager, page, record, staff
from app.ef.identity import Actor, Session
from app.modules.periods.schemas import ReportPolicyUpdate, TestingPeriodCreate

router = APIRouter()


async def calendar(db):
    policies = await latest(db, "py.period")
    result = {}
    for s in await rows(
        db,
        """SELECT s.*,EXISTS(SELECT 1 FROM audit_logs WHERE action='semester.close' AND entity_type='semester' AND entity_id=CAST(s.id AS CHAR)) closed,
        (SELECT requires_paper_reports FROM orders WHERE semester_id=s.id AND status='issued' ORDER BY id DESC LIMIT 1) paper
        FROM semesters s ORDER BY semester_year DESC,semester_part DESC""",
    ):
        y, p, i = s["semester_year"], s["semester_part"], s["id"]
        pos = y * 2 + p - 1
        item = dict(
            id=i,
            name=semester_label(y, p),
            academic_year=academic_year(y, p),
            semester=3 - p,
            start_date=date(y, 2, 1) if p == 1 else date(y, 9, 1),
            end_date=date(y, 8, 31) if p == 1 else date(y + 1, 1, 31),
            status="OPEN"
            if pos == semester_position()
            else "DRAFT"
            if pos > semester_position()
            else "CLOSED",
            paper_reports_required=False,
        )
        item.update(policies.get(i, {}))
        # Audit snapshots use JSON dates while defaults already use date objects.
        for field in ("start_date", "end_date"):
            if isinstance(item[field], str):
                item[field] = date.fromisoformat(item[field])
        if s["paper"] is not None:
            item["paper_reports_required"] = bool(s["paper"])
        if s["closed"]:
            item["status"] = "CLOSED"
        result[i] = item
    return result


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
    params = dict(y=data.start_date.year, p=3 - data.semester, part=data.semester)
    if pid:
        await editable(db, pid, planning=True)
        await execute(
            db,
            "UPDATE semesters SET semester_year=:y,semester_part=:p,year_part=:part WHERE id=:id",
            id=pid,
            **params,
        )
    else:
        pid = (
            await execute(
                db,
                "INSERT INTO semesters(semester_year,semester_part,year_part) VALUES(:y,:p,:part)",
                **params,
            )
        ).lastrowid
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
    from app.ef.directory import remove

    await remove(db, actor, "semesters", pid)


# Faculties and chairs have independent primary keys. Reserve the upper range for chairs.
CHAIR = 1_000_000_000


@router.get("/departments")
async def units(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    staff(actor)
    data = await rows(
        db,
        """SELECT id,faculty_name name,NULL parent_id,'FACULTY' type,NULL short_name FROM faculties
        UNION ALL SELECT id+:base,name,faculty_id,'DEPARTMENT',NULL FROM departments""",
        base=CHAIR,
    )
    attrs = await latest(db, "py.unit")
    for item in data:
        item.update(attrs.get(item["id"], {}))
    return page(data, offset, limit)


@router.get("/disciplines")
async def disciplines(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    staff(actor)
    data = await rows(
        db,
        "SELECT id,name,department_id+:base department_id,NULL external_id FROM disciplines ORDER BY id",
        base=CHAIR,
    )
    attrs = await latest(db, "py.discipline")
    for item in data:
        item.update(attrs.get(item["id"], {}))
    return page(data, offset, limit)


@router.get("/programs")
async def programs(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    staff(actor)
    return page(
        await rows(
            db,
            "SELECT p.id,p.name,p.cypher_of_the_direction code,d.faculty_id FROM study_programs p LEFT JOIN departments d ON d.id=p.department_id ORDER BY p.id",
        ),
        offset,
        limit,
    )


GROUPS = """SELECT g.id,g.group_number name,g.study_program_id,p.department_id+:base department_id,d.faculty_id,
    CASE WHEN g.group_number REGEXP '^[0-9]{2}' THEN 2000+CAST(LEFT(g.group_number,2) AS UNSIGNED) END admission_year,NULL external_id
    FROM study_groups g LEFT JOIN study_programs p ON p.id=g.study_program_id LEFT JOIN departments d ON d.id=p.department_id
    WHERE g.is_active=1 ORDER BY g.id"""


@router.get("/groups")
async def groups(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    staff(actor)
    data = await rows(db, GROUPS, base=CHAIR)
    attrs = await latest(db, "py.group")
    for item in data:
        item.update(attrs.get(item["id"], {}))
    return page(data, offset, limit)


@router.get("/students")
async def students(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    manager(actor)
    return page(
        await rows(
            db,
            "SELECT s.id,s.group_id,u.name full_name,u.external_id FROM students s JOIN users u ON s.user_id=u.id ORDER BY s.id",
        ),
        offset,
        limit,
    )
