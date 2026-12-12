"""Small EF reference tables with typed request bodies and protected parent records."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.db.queries import audit, execute, lock_plan, one, rows, semester_position
from app.modules.users.dependencies import (
    ADMIN_ROLES,
    MANAGER_ROLES,
    Actor,
    Session,
    require_role,
    role_code,
)

router = APIRouter(tags=["directories"])
Name = Annotated[str, Field(min_length=1, max_length=255)]
Id = Annotated[int, Field(gt=0)]


class Entry(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, str_strip_whitespace=True, extra="forbid")


class Faculty(Entry):
    faculty_name: Name


class Department(Entry):
    name: Name
    faculty_id: Id | None = None


class Discipline(Entry):
    name: Name
    department_id: Id | None = None


class StudyProgram(Discipline):
    cypher_of_the_direction: Name | None = None


class Role(Entry):
    role_name: Name


class Status(Entry):
    status_name: Name


class Student(Entry):
    group_id: Id
    user_id: Id


class Semester(Entry):
    semester_year: int = Field(ge=1900, le=9999)
    semester_part: Literal[1, 2]
    year_part: Literal[1, 2]


async def protect_references(db, table, identifier):
    # EF defines cascading deletes on several parents. Never silently remove related work.
    refs = await rows(
        db,
        """SELECT TABLE_NAME child,COLUMN_NAME col FROM information_schema.KEY_COLUMN_USAGE
        WHERE TABLE_SCHEMA=DATABASE() AND REFERENCED_TABLE_SCHEMA=DATABASE()
        AND REFERENCED_TABLE_NAME=:table AND REFERENCED_COLUMN_NAME='id'""",
        table=table,
    )
    for ref in refs:
        child, col = ref["child"], ref["col"]
        if not child.isidentifier() or not col.isidentifier():
            raise HTTPException(409, "Неподдерживаемая связь справочника")
        if await rows(db, f"SELECT 1 FROM `{child}` WHERE `{col}`=:id LIMIT 1", id=identifier):
            raise HTTPException(409, "Запись используется в связанных данных")


def register(table, model):
    """Only the fixed table list below and Pydantic field names become SQL identifiers."""
    prefix = "/programs" if model is StudyProgram else "/" + table
    access = ADMIN_ROLES if model in (Role, Status) else MANAGER_ROLES
    projection = "id," + ",".join(f"{key} AS {to_camel(key)}" for key in model.model_fields)

    async def get_all(db: Session, actor: Actor):
        require_role(actor, access)
        return await rows(db, f"SELECT {projection} FROM {table} ORDER BY id")

    async def get_one(id: Id, db: Session, actor: Actor):
        require_role(actor, access)
        return await one(db, f"SELECT {projection} FROM {table} WHERE id=:id", id=id)

    async def save(db, actor, data, identifier=None):
        require_role(actor, access)
        if identifier is not None and identifier <= 0:
            raise HTTPException(422, "Некорректный идентификатор")
        async with db.begin():
            await lock_plan(db)
            if identifier:
                old = await one(
                    db, f"SELECT id FROM {table} WHERE id=:id FOR UPDATE", id=identifier
                )
                if model in (Role, Status, Semester):
                    await protect_references(db, table, old["id"])
            if data is None:
                await protect_references(db, table, identifier)
                await execute(db, f"DELETE FROM {table} WHERE id=:id", id=identifier)
                action = "delete"
            else:
                params = data.model_dump()
                if model is Semester:
                    if data.semester_part == data.year_part or await rows(
                        db,
                        """SELECT id FROM semesters WHERE semester_year=:semester_year
                        AND semester_part=:semester_part AND id<>:id""",
                        id=identifier or 0,
                        **params,
                    ):
                        raise HTTPException(409, "Проверьте год и номер семестра")
                if identifier:
                    fields = ",".join(f"{k}=:{k}" for k in params)
                    await execute(
                        db, f"UPDATE {table} SET {fields} WHERE id=:id", id=identifier, **params
                    )
                    action = "update"
                else:
                    fields = ",".join(params)
                    values = ",".join(":" + k for k in params)
                    identifier = (
                        await execute(
                            db, f"INSERT INTO {table} ({fields}) VALUES({values})", **params
                        )
                    ).lastrowid
                    action = "create"
            await audit(db, actor, f"{table}.{action}", table, identifier)
            if model in (StudyProgram, Department, Faculty, Semester):
                await execute(db, "UPDATE testing_planning_state SET version=version+1 WHERE id=1")
            return dict(id=identifier)

    async def create(data: model, db: Session, actor: Actor):
        return await save(db, actor, data)

    async def update(data: model, db: Session, actor: Actor, id: Id):
        return await save(db, actor, data, id)

    async def delete(db: Session, actor: Actor, id: Id):
        return await save(db, actor, None, id)

    if model not in (Semester, Role, StudyProgram):
        router.add_api_route(prefix, get_all, methods=["GET"])
    router.add_api_route(prefix + "/{id}", get_one, methods=["GET"])
    router.add_api_route(prefix, create, methods=["POST"], status_code=201)
    router.add_api_route(prefix + "/{id}", update, methods=["PUT"])
    router.add_api_route(prefix + "/{id}", delete, methods=["DELETE"])


register("faculties", Faculty)
register("departments", Department)
register("disciplines", Discipline)
register("roles", Role)
register("statuses", Status)
register("students", Student)
register("semesters", Semester)
register("study_programs", StudyProgram)


@router.get("/groups/{group_id}")
async def group(group_id: Id, db: Session, actor: Actor):
    return await one(
        db,
        """SELECT id,group_number groupNumber,study_program_id studyProgramId,
        education_level educationLevel,is_active isActive FROM study_groups WHERE id=:id""",
        id=group_id,
    )


@router.get("/admin/teaching-directory")
async def teaching_directory(db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    return {
        "programs": await rows(db, "SELECT id,name FROM study_programs ORDER BY name,id"),
        "disciplines": await rows(db, "SELECT id,name FROM disciplines ORDER BY name,id"),
        "teachers": await active_users_by_role(db, "teacher"),
        "curriculum": await rows(
            db,
            """SELECT study_program_id programId,discipline_id disciplineId
            FROM study_program_disciplines""",
        ),
        "assignments": await rows(
            db,
            """SELECT discipline_id disciplineId,responsible_teacher_id teacherId
            FROM discipline_teacher WHERE discipline_id IS NOT NULL AND responsible_teacher_id IS NOT NULL""",
        ),
    }


async def active_users_by_role(db, requested_role):
    result = await rows(
        db,
        """SELECT DISTINCT u.id,COALESCE(u.name,u.email,CAST(u.id AS CHAR)) name,r.role_name
           FROM users u JOIN user_role ur ON ur.user_id=u.id JOIN roles r ON r.id=ur.role_id
           LEFT JOIN statuses s ON s.id=u.status_id
           WHERE s.status_name IS NULL OR LOWER(TRIM(s.status_name)) IN ('активен','active')
           ORDER BY name,u.id""",
    )
    return list(
        {
            user["id"]: {"id": user["id"], "name": user["name"]}
            for user in result
            if role_code(user["role_name"]) == requested_role
        }.values()
    )


class DirectorySelection(BaseModel):
    ids: list[Id] = Field(max_length=1000)


@router.put("/admin/teaching-directory/programs/{program_id}")
async def update_curriculum(program_id: Id, data: DirectorySelection, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    async with db.begin():
        await lock_plan(db)
        await one(db, "SELECT id FROM study_programs WHERE id=:id FOR UPDATE", id=program_id)
        available = {entry["id"] for entry in await rows(db, "SELECT id FROM disciplines")}
        requested = set(data.ids)
        if requested - available:
            raise HTTPException(422, "В списке есть неизвестная дисциплина")
        previous = {
            entry["discipline_id"]
            for entry in await rows(
                db,
                "SELECT discipline_id FROM study_program_disciplines WHERE study_program_id=:id",
                id=program_id,
            )
        }
        for discipline in previous - requested:
            await execute(
                db,
                """DELETE FROM study_program_disciplines
                WHERE study_program_id=:id AND discipline_id=:discipline""",
                id=program_id,
                discipline=discipline,
            )
        for discipline in requested - previous:
            await execute(
                db,
                """INSERT INTO study_program_disciplines(study_program_id,discipline_id)
                VALUES(:id,:discipline)""",
                id=program_id,
                discipline=discipline,
            )
        await audit(db, actor, "curriculum.update", "study_program", program_id)
    return {"success": True}


@router.put("/admin/teaching-directory/disciplines/{discipline_id}")
async def update_teachers(discipline_id: Id, data: DirectorySelection, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    async with db.begin():
        await lock_plan(db)
        await one(db, "SELECT id FROM disciplines WHERE id=:id FOR UPDATE", id=discipline_id)
        requested = set(data.ids)
        if requested - {user["id"] for user in await active_users_by_role(db, "teacher")}:
            raise HTTPException(422, "Выберите действующих преподавателей")
        previous = {
            entry["responsible_teacher_id"]
            for entry in await rows(
                db,
                """SELECT responsible_teacher_id FROM discipline_teacher
                   WHERE discipline_id=:id AND responsible_teacher_id IS NOT NULL""",
                id=discipline_id,
            )
        }
        for teacher in previous - requested:
            await execute(
                db,
                """DELETE FROM discipline_teacher
                WHERE discipline_id=:id AND responsible_teacher_id=:teacher""",
                id=discipline_id,
                teacher=teacher,
            )
        for teacher in requested - previous:
            await execute(
                db,
                """INSERT INTO discipline_teacher(discipline_id,responsible_teacher_id)
                VALUES(:id,:teacher)""",
                id=discipline_id,
                teacher=teacher,
            )
        await audit(db, actor, "discipline.teachers.update", "discipline", discipline_id)
    return {"success": True}


@router.get("/admin/teaching-directory/groups")
async def roster_groups(db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    current_members = await rows(
        db,
        """SELECT s.group_id groupId,s.user_id userId,
        COALESCE(u.name,u.email,CAST(u.id AS CHAR)) name FROM students s JOIN users u ON u.id=s.user_id
        ORDER BY s.id""",
    )
    accounts = {
        row["id"]: dict(**row, eligible=True) for row in await active_users_by_role(db, "student")
    }
    for member in current_members:
        accounts.setdefault(
            member["userId"], dict(id=member["userId"], name=member["name"], eligible=False)
        )
    return {
        "groups": await rows(
            db,
            "SELECT id,group_number name FROM study_groups WHERE is_active=1 ORDER BY group_number",
        ),
        "students": sorted(accounts.values(), key=lambda account: account["name"].casefold()),
        "members": current_members,
    }


@router.put("/admin/teaching-directory/groups/{group_id}")
async def update_roster(group_id: Id, data: DirectorySelection, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    async with db.begin():
        await lock_plan(db)
        await one(
            db, "SELECT id FROM study_groups WHERE id=:id AND is_active=1 FOR UPDATE", id=group_id
        )
        members = await rows(
            db, "SELECT id,user_id FROM students WHERE group_id=:gid FOR UPDATE", gid=group_id
        )
        previous = {entry["user_id"] for entry in members}
        requested = set(data.ids)
        if previous == requested:
            return {"success": True}
        if (
            requested
            - previous
            - {user["id"] for user in await active_users_by_role(db, "student")}
        ):
            raise HTTPException(422, "Выберите действующих студентов")
        if await rows(
            db,
            """SELECT t.id FROM testing t JOIN semesters s ON s.id=t.semester_id
                   WHERE t.group_id=:gid AND s.semester_year*2+s.semester_part-1>=:position AND (
                        t.status IN ('Completed','InProgress')
                        OR EXISTS(SELECT 1 FROM testing_student_results a WHERE a.testing_id=t.id)
                        OR EXISTS(SELECT 1 FROM report_assessment_results a WHERE a.report_id=t.report_id)
                        OR EXISTS(SELECT 1 FROM reports r WHERE r.id=t.report_id AND r.file_path IS NOT NULL)
                   ) LIMIT 1""",
            gid=group_id,
            position=semester_position(),
        ):
            raise HTTPException(409, "По группе уже есть результаты или загруженный отчёт")
        for user_id in requested - previous:
            if await rows(
                db,
                "SELECT id FROM students WHERE user_id=:uid AND group_id<>:gid",
                uid=user_id,
                gid=group_id,
            ):
                raise HTTPException(409, "Один из студентов уже числится в другой группе")
        for member in members:
            if member["user_id"] not in requested:
                await execute(db, "DELETE FROM students WHERE id=:id", id=member["id"])
        for user_id in sorted(requested - previous):
            await execute(
                db,
                "INSERT INTO students(group_id,user_id) VALUES(:gid,:uid)",
                gid=group_id,
                uid=user_id,
            )
        await audit(
            db,
            actor,
            "roster.update",
            "study_group",
            group_id,
            previous=str(len(previous)),
            following=str(len(requested)),
        )
    return {"success": True}
