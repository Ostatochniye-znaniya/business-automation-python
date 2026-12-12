from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.db.queries import execute, lock_plan
from app.modules.users.dependencies import MANAGER_ROLES, Actor, Session, require_role

router = APIRouter(tags=["catalogs"])
EntityId = Annotated[int, Path(gt=0)]


@router.get("/semesters")
async def semesters(session: Session, actor: Actor):
    results = await session.execute(
        text("""
        SELECT id, semester_year AS semesterYear, semester_part AS semesterPart,
               year_part AS yearPart, student_list_formation_start_date AS studentListFormationStartDate,
               student_list_formation_end_date AS studentListFormationEndDate
        FROM semesters ORDER BY semester_year DESC, semester_part DESC, id DESC
    """)
    )
    return [dict(row) for row in results.mappings()]


@router.get("/programs")
async def programs(session: Session, actor: Actor):
    rows = await session.execute(
        text("""
        SELECT id, name, department_id AS departmentId, cypher_of_the_direction AS cypherOfTheDirection
        FROM study_programs ORDER BY name,id
    """)
    )
    return [dict(row) for row in rows.mappings()]


@router.get("/groups")
async def groups(session: Session, actor: Actor):
    rows = await session.execute(
        text("""
        SELECT id, group_number AS groupNumber, study_program_id AS studyProgramId,
               education_level AS educationLevel, is_active AS isActive
        FROM study_groups ORDER BY group_number, id
    """)
    )
    return [dict(row) for row in rows.mappings()]


class StudyGroupSave(BaseModel):
    groupNumber: str = Field(min_length=1, max_length=50)
    studyProgramId: int = Field(gt=0)
    educationLevel: Literal["bachelor", "specialist", "master"] | None = None


async def require_program(session: Session, program_id: int) -> None:
    if (
        await session.scalar(
            text("SELECT id FROM study_programs WHERE id = :id"), {"id": program_id}
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Учебная программа не найдена")


@router.post("/groups", status_code=201)
async def create_group(data: StudyGroupSave, session: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    async with session.begin():
        await lock_plan(session)
        await execute(session, "UPDATE testing_planning_state SET version=version+1 WHERE id=1")
        await require_program(session, data.studyProgramId)
        result = await session.execute(
            text("""
                INSERT INTO study_groups (group_number, study_program_id, education_level, is_active)
                VALUES (:groupNumber, :studyProgramId, :educationLevel, TRUE)
            """),
            data.model_dump(),
        )
    return {"id": result.lastrowid}


@router.put("/groups/{group_id}", status_code=204)
async def update_group(group_id: EntityId, data: StudyGroupSave, session: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    async with session.begin():
        await lock_plan(session)
        await execute(session, "UPDATE testing_planning_state SET version=version+1 WHERE id=1")
        await require_program(session, data.studyProgramId)
        result = await session.execute(
            text("""
                UPDATE study_groups
                SET group_number = :groupNumber, study_program_id = :studyProgramId,
                    education_level = COALESCE(:educationLevel, education_level)
                WHERE id = :id
            """),
            {**data.model_dump(), "id": group_id},
        )
        if not result.rowcount:
            raise HTTPException(status_code=404, detail="Группа не найдена")
    return Response(status_code=204)


@router.delete("/groups/{group_id}", status_code=204)
async def delete_group(group_id: EntityId, session: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    async with session.begin():
        await lock_plan(session)
        await execute(session, "UPDATE testing_planning_state SET version=version+1 WHERE id=1")
        group = await session.scalar(
            text("SELECT id FROM study_groups WHERE id = :id FOR UPDATE"),
            {"id": group_id},
        )
        if group is None:
            raise HTTPException(status_code=404, detail="Группа не найдена")
        if await session.scalar(
            text("""
                SELECT EXISTS(SELECT 1 FROM students WHERE group_id = :id)
                       OR EXISTS(SELECT 1 FROM testing WHERE group_id = :id)
                       OR EXISTS(SELECT 1 FROM recommendation_history WHERE study_group_id=:id)
                       OR EXISTS(SELECT 1 FROM group_participation_decisions
                                 WHERE selected_group_id=:id OR recommended_group_id=:id)
            """),
            {"id": group_id},
        ):
            raise HTTPException(
                status_code=409, detail="Удаление группы с участниками или проверками запрещено"
            )
        await session.execute(text("DELETE FROM study_groups WHERE id = :id"), {"id": group_id})
    return Response(status_code=204)
