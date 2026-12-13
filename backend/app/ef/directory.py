"""Management writes. Never let an EF cascade erase historical tests or students."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.db.queries import one, rows
from app.db.tables import metadata
from app.ef.catalog import CHAIR
from app.ef.common import manager, record
from app.ef.identity import Actor, Session
from app.modules.departments.schemas import DepartmentCreate
from app.modules.disciplines.schemas import DisciplineCreate
from app.modules.groups.schemas import GroupSave, StudyProgramCreate
from app.modules.students.schemas import StudentCreate

router = APIRouter()


async def store(db, actor, table, uid, **fields):
    manager(actor)
    t = metadata.tables[table]
    if uid:
        if not await db.scalar(select(t.c.id).where(t.c.id == uid).with_for_update()):
            raise HTTPException(404, "Запись не найдена")
        await db.execute(t.update().where(t.c.id == uid).values(**fields))
    else:
        uid = (await db.execute(t.insert().values(**fields))).lastrowid
    await record(db, actor, "directory.save", table, uid)
    return uid


async def chair(db, unit):
    if not unit:
        return None
    if unit > CHAIR:
        return unit - CHAIR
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
    if uid and (uid > CHAIR) != (data.type == "DEPARTMENT"):
        raise HTTPException(409, "Нельзя менять уровень подразделения")
    if data.type == "DEPARTMENT":
        if not data.parent_id or data.parent_id > CHAIR:
            raise HTTPException(422, "Выберите факультет")
        uid = CHAIR + await store(
            db,
            actor,
            "departments",
            uid - CHAIR if uid else None,
            name=data.name,
            faculty_id=data.parent_id,
        )
    else:
        uid = await store(db, actor, "faculties", uid, faculty_name=data.name)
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
            unit = CHAIR + old["department_id"]
    uid = await store(
        db,
        actor,
        "study_programs",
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
        "study_groups",
        uid,
        group_number=data.name,
        study_program_id=data.study_program_id,
    )
    await record(
        db,
        actor,
        "py.group",
        "study_group",
        uid,
        dict(
            external_id=data.external_id,
            admission_year=data.admission_year,
            period_ids=data.period_ids,
        ),
    )
    await db.commit()
    return dict(id=uid, **data.model_dump())


@router.post("/disciplines")
@router.put("/disciplines/{uid}")
async def discipline(data: DisciplineCreate, db: Session, actor: Actor, uid: int | None = None):
    manager(actor)
    uid = await store(
        db,
        actor,
        "disciplines",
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
    user = await store(db, actor, "users", user, name=data.full_name, external_id=data.external_id)
    uid = await store(db, actor, "students", uid, user_id=user, group_id=data.group_id)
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
    if uid > CHAIR:
        await remove(db, actor, "departments", uid - CHAIR)
    else:
        await remove(db, actor, "faculties", uid)


@router.delete("/disciplines/{uid}", status_code=204)
async def delete_discipline(uid: int, db: Session, actor: Actor):
    await remove(db, actor, "disciplines", uid)
