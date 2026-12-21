"""Management writes. Never let an EF cascade erase historical tests or students."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.common import latest, manager, record
from app.db.queries import one, rows
from app.db.tables import metadata
from app.modules.departments.models import Department, Faculty
from app.modules.departments.schemas import DepartmentCreate
from app.modules.departments.units import department_id, department_key
from app.modules.disciplines.models import Discipline
from app.modules.disciplines.schemas import DisciplineCreate
from app.modules.groups.models import StudyGroup, StudyProgram
from app.modules.groups.schemas import GroupSave, StudyProgramCreate
from app.modules.students.models import Student
from app.modules.students.schemas import StudentCreate
from app.modules.users.identity import Actor, Session
from app.modules.users.models import User

router = APIRouter()


async def store(db, actor, model, uid, **fields):
    manager(actor)
    if uid is None:
        entity = model(**fields)
        db.add(entity)
    else:
        entity = await db.get(model, uid, with_for_update=True)
        if entity is None:
            raise HTTPException(404, "Запись не найдена")
        for field, value in fields.items():
            setattr(entity, field, value)
    await db.flush()
    await record(db, actor, "directory.save", model.__table__.name, entity.id)
    return entity.id


async def chair(db, unit):
    if not unit:
        return None
    if department_id(unit) is not None:
        return department_id(unit)
    matches = await rows(
        db, "SELECT id FROM departments WHERE faculty_id=:i ORDER BY id LIMIT 2", i=unit
    )
    if len(matches) == 1:
        return matches[0]["id"]
    raise HTTPException(422, "Укажите конкретную кафедру факультета")


@router.post("/department-management")
@router.put("/department-management/{uid}")
async def unit(data: DepartmentCreate, db: Session, actor: Actor, uid: int | None = None):
    manager(actor)
    if uid and (department_id(uid) is not None) != (data.type == "DEPARTMENT"):
        raise HTTPException(409, "Нельзя менять уровень подразделения")
    if data.type == "DEPARTMENT":
        if not data.parent_id or department_id(data.parent_id) is not None:
            raise HTTPException(422, "Выберите факультет")
        uid = department_key(
            await store(
                db,
                actor,
                Department,
                department_id(uid),
                name=data.name,
                faculty_id=data.parent_id,
            )
        )
    else:
        uid = await store(db, actor, Faculty, uid, faculty_name=data.name)
    await record(
        db,
        actor,
        "py.unit",
        "unit",
        uid,
        dict(short_name=data.short_name, type=data.type, parent_id=data.parent_id),
    )
    await db.commit()
    return dict(id=uid, **data.model_dump())


@router.post("/catalog/programs")
@router.put("/catalog/programs/{uid}")
async def program(data: StudyProgramCreate, db: Session, actor: Actor, uid: int | None = None):
    manager(actor)
    unit = data.faculty_id
    if uid:
        old = await one(
            db,
            "SELECT p.department_id,d.faculty_id FROM study_programs p LEFT JOIN departments d ON d.id=p.department_id WHERE p.id=:i",
            i=uid,
        )
        if old["faculty_id"] == unit:
            unit = department_key(old["department_id"])
    uid = await store(
        db,
        actor,
        StudyProgram,
        uid,
        name=data.name,
        cypher_of_the_direction=data.code,
        department_id=await chair(db, unit),
    )
    await db.commit()
    return dict(id=uid, **data.model_dump())


@router.post("/catalog/groups")
@router.put("/catalog/groups/{uid}")
async def group(data: GroupSave, db: Session, actor: Actor, uid: int | None = None):
    manager(actor)
    if not data.study_program_id:
        raise HTTPException(422, "Укажите направление")
    uid = await store(
        db,
        actor,
        StudyGroup,
        uid,
        group_number=data.name,
        study_program_id=data.study_program_id,
        **data.model_dump(include={"education_level"}, exclude_unset=True),
    )
    attrs = (await latest(db, "py.group")).get(uid, {})
    attrs.update(
        data.model_dump(
            include={"external_id", "admission_year", "period_ids", "study_form"},
            exclude_unset=True,
        )
    )
    await record(db, actor, "py.group", "study_group", uid, attrs)
    level = (await db.get(StudyGroup, uid)).education_level
    await db.commit()
    return {"id": uid, **data.model_dump(), **attrs, "education_level": level}


@router.post("/disciplines")
@router.put("/disciplines/{uid}")
async def discipline(data: DisciplineCreate, db: Session, actor: Actor, uid: int | None = None):
    manager(actor)
    uid = await store(
        db,
        actor,
        Discipline,
        uid,
        name=data.name,
        department_id=await chair(db, data.department_id),
    )
    await record(db, actor, "py.discipline", "discipline", uid, dict(external_id=data.external_id))
    await db.commit()
    return dict(id=uid, **data.model_dump())


@router.post("/students")
@router.put("/students/{uid}")
async def student(data: StudentCreate, db: Session, actor: Actor, uid: int | None = None):
    manager(actor)
    user = None
    if uid:
        s = await one(db, "SELECT user_id,group_id FROM students WHERE id=:i FOR UPDATE", i=uid)
        user = s["user_id"]
        if await rows(db, "SELECT id FROM user_role WHERE user_id=:i LIMIT 1", i=user):
            raise HTTPException(409, "Измените профиль в общем справочнике")
        if await rows(
            db,
            "SELECT t.id FROM testing t JOIN testing_student_results r ON t.id=r.testing_id WHERE t.group_id=:i LIMIT 1",
            i=s["group_id"],
        ):
            raise HTTPException(409, "В группе уже есть результаты")
    user = await store(db, actor, User, user, name=data.full_name, external_id=data.external_id)
    uid = await store(db, actor, Student, uid, user_id=user, group_id=data.group_id)
    await db.commit()
    return dict(id=uid, **data.model_dump())


async def remove(db, actor, name, uid):
    manager(actor)
    t = metadata.tables[name]
    if not await db.scalar(select(t.c.id).where(t.c.id == uid).with_for_update()):
        raise HTTPException(404, "Запись не найдена")
    for child in metadata.tables.values():
        for fk in child.foreign_keys:
            if fk.column.table is t and await db.scalar(
                select(fk.parent).where(fk.parent == uid).limit(1)
            ):
                raise HTTPException(409, "Запись используется")
    await db.execute(t.delete().where(t.c.id == uid))
    await record(db, actor, "directory.delete", name, uid)
    await db.commit()


@router.delete("/department-management/{uid}", status_code=204)
async def delete_unit(uid: int, db: Session, actor: Actor):
    if department_id(uid) is not None:
        await remove(db, actor, "departments", department_id(uid))
    else:
        await remove(db, actor, "faculties", uid)


@router.delete("/disciplines/{uid}", status_code=204)
async def delete_discipline(uid: int, db: Session, actor: Actor):
    await remove(db, actor, "disciplines", uid)
