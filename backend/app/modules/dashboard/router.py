import json
from uuid import uuid4

from fastapi import APIRouter, HTTPException, UploadFile
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.db.queries import current_semester, execute, lock_plan, one, rows, semester_label
from app.modules.dashboard.analytical_report import analytical_sections, render_analytical
from app.modules.dashboard.historical_report import import_pdf, render_history
from app.modules.reports.router import PDF, faculty, options, stored, upload_transaction
from app.modules.users.dependencies import MANAGER_ROLES, Actor, Session, require_role

router = APIRouter(tags=["statistics"])
COUNTS = (
    "groupCount",
    "expectedReports",
    "submittedReports",
    "eReportDone",
    "pReportDone",
    "eReportRemarks",
    "pReportRemarks",
)


def aggregate(items):
    return {k: sum(item[k] for item in items) for k in COUNTS}


def scope(actor, fid, did):
    if actor.has_role(MANAGER_ROLES):
        return fid, did
    if actor.has_role({"rod", "department_responsible"}):
        return faculty(actor, {"rod", "department_responsible"}), did
    require_role(actor, {"hod"})
    if not actor.department_id:
        raise HTTPException(403, "Кафедра не определена")
    return None, actor.department_id


@router.get("/statistics/filters")
async def filters(db: Session, actor: Actor):
    scope(actor, None, None)
    return dict(
        semesters=[
            dict(
                id=s["id"],
                label=semester_label(s["semester_year"], s["semester_part"]),
                isSpring=s["semester_part"] == 1,
            )
            for s in await rows(
                db, "SELECT * FROM semesters ORDER BY semester_year DESC,semester_part DESC"
            )
        ]
    )


@router.get("/dashboard")
async def summary(
    db: Session,
    actor: Actor,
    semesterId: int | None = None,
    facultyId: int | None = None,
    departmentId: int | None = None,
):
    f, d = scope(actor, facultyId or None, departmentId or None)
    sem = (
        await one(db, "SELECT * FROM semesters WHERE id=:id", id=semesterId)
        if semesterId
        else await current_semester(db)
    )
    sid = sem["id"]
    orders = await rows(
        db,
        "SELECT id,requires_paper_reports paper FROM orders WHERE status='issued' AND semester_id=:sid ORDER BY id DESC LIMIT 1",
        sid=sid,
    )
    paper = bool(orders[0]["paper"]) if orders else True
    faculties = {}
    for r in await rows(
        db,
        """SELECT f.id fid,f.faculty_name faculty,d.id did,d.name dep,p.id pid,p.name program,p.cypher_of_the_direction code,
        g.id,g.group_number groupNumber,COUNT(*) expectedReports,SUM(r.file_path IS NOT NULL) submittedReports,
        SUM(IF(r.status='Signed',1,0)) eReportDone,SUM(IF(r.done_in_paper_form,1,0)) pReportDone,
        SUM(IF(r.status='Rejected',1,0)) eReportRemarks
        FROM testing t JOIN study_groups g ON g.id=t.group_id JOIN study_programs p ON p.id=g.study_program_id
        JOIN departments d ON d.id=p.department_id JOIN faculties f ON f.id=d.faculty_id LEFT JOIN reports r ON r.id=t.report_id
        WHERE t.semester_id=:sid AND (:f IS NULL OR :f=f.id) AND (:d IS NULL OR :d=d.id)
        AND COALESCE(t.status,'') NOT IN ('cancelled','canceled') GROUP BY f.id,d.id,p.id,g.id ORDER BY f.faculty_name,d.name,p.name,g.group_number""",
        sid=sid,
        f=f,
        d=d,
    ):
        fac = faculties.setdefault(
            r["fid"], dict(id=r["fid"], code=str(r["fid"]), name=r["faculty"], departments={})
        )
        dep = fac["departments"].setdefault(
            r["did"], dict(id=r["did"], name=r["dep"], studyPrograms={})
        )
        prog = dep["studyPrograms"].setdefault(
            r["pid"], dict(id=r["pid"], name=r["program"], code=r["code"] or "", groups=[])
        )
        group = dict(
            id=r["id"], groupNumber=r["groupNumber"], **{k: int(r.get(k, 0)) for k in COUNTS}
        )
        group.update(
            groupCount=1,
            eReportStatus="remarks"
            if r["eReportRemarks"]
            else "done"
            if r["eReportDone"] == r["expectedReports"]
            else "pending",
            pReportStatus="done"
            if not paper or r["pReportDone"] == r["expectedReports"]
            else "pending",
        )
        prog["groups"].append(group)
    for fac in faculties.values():
        fac["departments"] = list(fac["departments"].values())
        for dep in fac["departments"]:
            dep["studyPrograms"] = list(dep["studyPrograms"].values())
            for prog in dep["studyPrograms"]:
                prog.update(aggregate(prog["groups"]))
            dep.update(aggregate(dep["studyPrograms"]))
        fac.update(aggregate(fac["departments"]))
    return dict(
        semesterId=sid,
        semesterLabel=semester_label(sem["semester_year"], sem["semester_part"]),
        isSpring=sem["semester_part"] == 1,
        orderId=orders[0]["id"] if orders else None,
        requiresPaperReports=paper,
        faculties=list(faculties.values()),
    )


@router.get("/statistics/department")
async def details(
    db: Session, actor: Actor, semesterId: int | None = None, departmentId: int | None = None
):
    did = departmentId or actor.department_id
    _, did = scope(actor, None, did)
    s = await summary(db, actor, semesterId, None, did)
    for f in s["faculties"]:
        for dep in f["departments"]:
            if dep["id"] == did:
                return dict(
                    departmentId=did,
                    departmentName=dep["name"],
                    facultyCode=f["code"],
                    semesterId=s["semesterId"],
                    requiresPaperReports=s["requiresPaperReports"],
                    studyPrograms=dep["studyPrograms"],
                )
    dep = await one(db, "SELECT name,faculty_id FROM departments WHERE id=:id", id=did)
    fid, _ = scope(actor, None, did)
    if fid and dep["faculty_id"] != fid:
        raise HTTPException(403, "Нет доступа")
    return dict(
        departmentId=did,
        departmentName=dep["name"],
        facultyCode=str(dep["faculty_id"]),
        semesterId=s["semesterId"],
        requiresPaperReports=s["requiresPaperReports"],
        studyPrograms=[],
    )


@router.get("/statistics/reports")
async def progress(db: Session, actor: Actor, semesterId: int | None = None):
    s = await summary(db, actor, semesterId)
    current = await current_semester(db)
    total = aggregate(s["faculties"])
    return dict(
        **await filters(db, actor),
        currentSemesterId=current["id"],
        currentSemesterLabel=semester_label(current["semester_year"], current["semester_part"]),
        semesterId=s["semesterId"],
        semesterLabel=s["semesterLabel"],
        expectedReports=total["expectedReports"],
        submittedReports=total["submittedReports"],
        signedReports=total["eReportDone"],
    )


@router.get("/reports/analytical/filters")
async def analytical_filters(db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    s = await current_semester(db)
    return dict(
        semesters=options({x["id"]: x["label"] for x in (await filters(db, actor))["semesters"]}),
        currentSemesterId=s["id"],
        currentSemesterLabel=semester_label(s["semester_year"], s["semester_part"]),
    )


@router.get("/reports/analytical")
async def analytics(db: Session, actor: Actor, semesterId: int | None = None):
    require_role(actor, MANAGER_ROLES)
    items = await rows(
        db,
        """SELECT a.id,a.semester_id semesterId,a.faculty_id facultyId,COALESCE(f.faculty_name,'Все факультеты') facultyName,
        a.created_at createdAt,a.file_name fileName,a.group_count groupCount,a.student_count studentCount,
        a.aggregate_data_json IS NOT NULL isImportedSource,s.semester_year y,s.semester_part p FROM analytical_report_documents a
        JOIN semesters s ON s.id=a.semester_id LEFT JOIN faculties f ON f.id=a.faculty_id WHERE :sid IS NULL OR a.semester_id=:sid ORDER BY a.id DESC""",
        sid=semesterId,
    )
    for r in items:
        r.update(
            period=semester_label(r.pop("y"), r.pop("p")),
            isImportedSource=bool(r["isImportedSource"]),
        )
    return items


class Analytical(BaseModel):
    semesterId: int


@router.post("/reports/analytical")
async def create(data: Analytical, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    sid = data.semesterId
    async with upload_transaction(db) as put:
        s = await one(db, "SELECT * FROM semesters WHERE id=:s", s=sid)
        historical = await rows(
            db,
            """SELECT aggregate_data_json source FROM analytical_report_documents
            WHERE semester_id=:sid AND aggregate_data_json IS NOT NULL ORDER BY id DESC LIMIT 1""",
            sid=sid,
        )
        if historical:
            data = json.loads(historical[0]["source"])
            blob = await run_in_threadpool(render_history, data)
            return await save_historical(db, actor, put, sid, data, blob, "Сводный")
        sections, group_count, student_count = await analytical_sections(db, sid)
        key = f"analytics/{uuid4().hex}.pdf"
        blob = await run_in_threadpool(
            render_analytical,
            semester_label(s["semester_year"], s["semester_part"]),
            sections,
            group_count,
            student_count,
        )
        await put(key, blob, PDF)
        rid = (
            await execute(
                db,
                """INSERT INTO analytical_report_documents(semester_id,created_at,file_key,file_name,group_count,student_count)
            VALUES(:s,UTC_TIMESTAMP(6),:key,:name,:g,:n)""",
                s=sid,
                key=key,
                name=f"Аналитический_отчёт_{sid}.pdf",
                g=group_count,
                n=student_count,
            )
        ).lastrowid
        return next(r for r in await analytics(db, actor, sid) if r["id"] == rid)


@router.get("/reports/analytical/download/{rid}")
async def analytical_file(rid: int, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    r = await one(
        db, "SELECT file_key,file_name FROM analytical_report_documents WHERE id=:id", id=rid
    )
    return await stored(r["file_key"], r["file_name"])


async def save_historical(db, actor, put, sid, data, blob, kind):
    key = f"analytics/{uuid4().hex}.pdf"
    await put(key, blob, PDF)
    rid = (
        await execute(
            db,
            """INSERT INTO analytical_report_documents(semester_id,created_at,file_key,file_name,
        group_count,student_count,aggregate_data_json) VALUES(:sid,UTC_TIMESTAMP(6),:key,:name,:g,:n,:source)""",
            sid=sid,
            key=key,
            name=kind + "_аналитический_отчёт_2023-2024.pdf",
            g=data["TotalGroupCount"],
            n=data["TotalRosterCount"],
            source=json.dumps(data, ensure_ascii=False),
        )
    ).lastrowid
    return next(r for r in await analytics(db, actor, sid) if r["id"] == rid)


@router.post("/reports/analytical/import")
async def historical(file: UploadFile, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    size = 25 * 1024**2
    blob = await file.read(size + 1)
    if len(blob) > size or not blob.startswith(b"%PDF-"):
        raise HTTPException(422, "Укажите PDF до 25 МБ")
    data = await run_in_threadpool(import_pdf, blob)
    async with upload_transaction(db) as put:
        await lock_plan(db)
        matches = await rows(
            db,
            "SELECT id FROM semesters WHERE semester_year=2024 AND semester_part=1 ORDER BY id LIMIT 1",
        )
        sid = (
            matches[0]["id"]
            if matches
            else (
                await execute(
                    db,
                    "INSERT INTO semesters(semester_year,semester_part,year_part) VALUES(2024,1,2)",
                )
            ).lastrowid
        )
        return await save_historical(db, actor, put, sid, data, blob, "Исходный")
