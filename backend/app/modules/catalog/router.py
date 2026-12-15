from fastapi import APIRouter
from sqlalchemy import select

from app.api.common import latest, manager, page, staff
from app.modules.departments.models import Department, Faculty
from app.modules.departments.units import department_key
from app.modules.disciplines.models import Discipline
from app.modules.groups.models import StudyProgram
from app.modules.groups.service import group_rows
from app.modules.students.models import Student
from app.modules.users.identity import Actor, Session
from app.modules.users.models import User

router = APIRouter()


@router.get("/departments")
async def units(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    staff(actor)
    data = [
        dict(id=f.id, name=f.faculty_name, parent_id=None, type="FACULTY", short_name=None)
        for f in await db.scalars(select(Faculty).order_by(Faculty.id))
    ]
    data.extend(
        dict(
            id=department_key(d.id),
            name=d.name,
            parent_id=d.faculty_id,
            type="DEPARTMENT",
            short_name=None,
        )
        for d in await db.scalars(select(Department).order_by(Department.id))
    )
    attrs = await latest(db, "py.unit")
    for item in data:
        extra = attrs.get(item["id"], {})
        item["short_name"] = extra.get("short_name")
        if item["type"] == "FACULTY":
            item["type"] = extra.get("type", "FACULTY")
            item["parent_id"] = extra.get("parent_id")
    return page(data, offset, limit)


@router.get("/disciplines")
async def disciplines(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    staff(actor)
    data = [
        dict(id=d.id, name=d.name, department_id=department_key(d.department_id), external_id=None)
        for d in await db.scalars(select(Discipline).order_by(Discipline.id))
    ]
    attrs = await latest(db, "py.discipline")
    for item in data:
        item["external_id"] = attrs.get(item["id"], {}).get("external_id")
    return page(data, offset, limit)


@router.get("/programs")
async def programs(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    staff(actor)
    query = (
        select(
            StudyProgram.id,
            StudyProgram.name,
            StudyProgram.cypher_of_the_direction.label("code"),
            Department.faculty_id,
        )
        .outerjoin(Department)
        .order_by(StudyProgram.id)
    )
    return page([dict(row) for row in (await db.execute(query)).mappings()], offset, limit)


@router.get("/groups")
async def groups(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    staff(actor)
    data = await group_rows(db)
    attrs = await latest(db, "py.group")
    for item in data:
        extra = attrs.get(item["id"], {})
        for key in ("external_id", "admission_year", "period_ids"):
            if key in extra:
                item[key] = extra[key]
    return page(data, offset, limit)


@router.get("/students")
async def students(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    manager(actor)
    query = (
        select(Student.id, Student.group_id, User.name.label("full_name"), User.external_id)
        .join(User)
        .order_by(Student.id)
    )
    return page([dict(row) for row in (await db.execute(query)).mappings()], offset, limit)
