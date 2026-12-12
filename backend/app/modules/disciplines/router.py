from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db.queries import current_semester, ensure_open, execute, lock_plan, one, rows
from app.modules.testing.router import department
from app.modules.users.dependencies import Actor, Session

router = APIRouter(prefix="/disciplines", tags=["discipline selection"])


@router.get("/department")
async def get_department(db: Session, actor: Actor):
    return await one(db, "SELECT id,name FROM departments WHERE id=:id", id=department(actor))


async def slots(db, actor, gid=None):
    semester = await current_semester(db)
    return await rows(
        db,
        """SELECT t.id,t.discipline_id did,t.report_id rid,t.group_id groupId,g.group_number groupNumber,
        p.id studyProgramId,p.name studyProgramName,p.cypher_of_the_direction directionCode,
        s.id semesterId,s.semester_year semesterYear,s.semester_part semesterPart,
        (t.scheduled_date IS NOT NULL OR t.status IS NOT NULL OR t.external_request_sent_at IS NOT NULL
         OR t.selection_period_start IS NOT NULL OR r.file_path IS NOT NULL
         OR EXISTS(SELECT 1 FROM testing_teacher_approval a WHERE a.testing_id=t.id)
         OR EXISTS(SELECT 1 FROM report_assessment_results ar WHERE ar.report_id=t.report_id)
         OR EXISTS(SELECT 1 FROM testing_student_results sr WHERE sr.testing_id=t.id)) locked
        FROM testing t JOIN study_groups g ON g.id=t.group_id JOIN study_programs p ON p.id=g.study_program_id
        JOIN semesters s ON s.id=t.semester_id LEFT JOIN reports r ON r.id=t.report_id
        WHERE s.id=:sid AND p.department_id=:dep AND (:gid IS NULL OR g.id=:gid) ORDER BY g.group_number,t.id""",
        sid=semester["id"],
        dep=department(actor),
        gid=gid,
    )


async def catalog(db, pid):
    return await rows(
        db,
        """SELECT d.id,d.name,d.department_id departmentId,dep.name departmentName,
        f.id facultyId,f.faculty_name facultyName FROM study_program_disciplines pd
        JOIN disciplines d ON d.id=pd.discipline_id LEFT JOIN departments dep ON dep.id=d.department_id
        LEFT JOIN faculties f ON f.id=dep.faculty_id WHERE pd.study_program_id=:pid ORDER BY d.name""",
        pid=pid,
    )


@router.get("/groups")
async def groups(db: Session, actor: Actor):
    result = {}
    programs = {}
    for t in await slots(db, actor):
        gid, pid = t["groupId"], t["studyProgramId"]
        if pid not in programs:
            programs[pid] = {d["id"]: d for d in await catalog(db, pid)}
        if gid not in result:
            result[gid] = dict(
                **{k: v for k, v in t.items() if k not in ("id", "did", "rid", "locked")},
                disciplines=[],
                maxDisciplines=0,
                availableDisciplinesCount=len(programs[pid]),
            )
        g = result[gid]
        g["maxDisciplines"] = min(2, g["maxDisciplines"] + 1)
        if t["did"]:
            d = programs[pid].get(t["did"]) or await one(
                db, "SELECT id,name FROM disciplines WHERE id=:id", id=t["did"]
            )
            g["disciplines"].append(
                dict(**d, isInStudyProgram=t["did"] in programs[pid], locked=bool(t["locked"]))
            )
    return list(result.values())


@router.get("/available/{gid}")
async def available(gid: int, db: Session, actor: Actor):
    tests = await slots(db, actor, gid)
    if not tests:
        raise HTTPException(404, "Группа не участвует в проверке")
    locked = {t["did"] for t in tests if t["locked"]}
    return [
        dict(**d, isInStudyProgram=True, locked=d["id"] in locked)
        for d in await catalog(db, tests[0]["studyProgramId"])
    ]


class Selection(BaseModel):
    semesterId: int
    disciplineIds: list[int] = Field(max_length=2)


@router.put("/selection/{gid}")
async def select_disciplines(gid: int, data: Selection, db: Session, actor: Actor):
    async with db.begin():
        await lock_plan(db)
        await ensure_open(db, data.semesterId)
        tests = await slots(db, actor, gid)
        if not tests or tests[0]["semesterId"] != data.semesterId:
            raise HTTPException(409, "Группа или семестр изменились")
        chosen = set(data.disciplineIds)
        existing = {t["did"] for t in tests if t["did"]}
        allowed = {d["id"] for d in await catalog(db, tests[0]["studyProgramId"])}
        if (
            len(chosen) != len(data.disciplineIds)
            or len(chosen) > len(tests)
            or chosen - allowed - existing
        ):
            raise HTTPException(422, "Выберите разные дисциплины учебной программы")
        new = sorted(chosen - existing)
        for t in tests:
            if t["did"] in chosen:
                continue
            if t["locked"]:
                if t["did"]:
                    raise HTTPException(409, "По дисциплине уже началась проверка")
                continue
            did = new.pop() if new else None
            rid = None
            if did:
                rid = (
                    await execute(
                        db,
                        "INSERT INTO reports(discipline_id,status) VALUES(:did,'Pending')",
                        did=did,
                    )
                ).lastrowid
            await execute(
                db,
                "UPDATE testing SET discipline_id=:d,report_id=:r WHERE id=:id",
                d=did,
                r=rid,
                id=t["id"],
            )
            if t["rid"]:
                await execute(
                    db,
                    """DELETE FROM reports WHERE id=:id AND file_path IS NULL AND uploaded_at IS NULL
                    AND result_of_attestation IS NULL AND reviewed_at IS NULL AND teacher_id IS NULL
                    AND NOT EXISTS(SELECT 1 FROM testing t WHERE t.report_id=reports.id)
                    AND NOT EXISTS(SELECT 1 FROM report_assessment_results a WHERE a.report_id=reports.id)""",
                    id=t["rid"],
                )
        if new:
            raise HTTPException(409, "Недостаточно свободных мест")
        await execute(db, "UPDATE testing_planning_state SET version=version+1 WHERE id=1")
    return {"success": True}
