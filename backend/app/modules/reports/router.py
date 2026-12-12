"""Versioned uploads and downloads. All document keys are generated on the server."""

import logging
import re
from contextlib import asynccontextmanager
from io import BytesIO
from typing import Literal
from urllib.parse import quote
from uuid import uuid4
from zipfile import ZipFile

from docx import Document
from fastapi import APIRouter, Form, HTTPException, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.db.queries import (
    academic_year,
    audit,
    ensure_open,
    execute,
    lock_plan,
    one,
    protect_report,
    rows,
    semester_label,
)
from app.integrations.student_directory import fetch_roster
from app.modules.reports.documents import TEMPLATE, report_docx, report_pdf, schedule_pdf
from app.modules.reports.review import available_report
from app.modules.reports.schedules import file_version
from app.modules.reports.storage import delete_document, read_document, write_document
from app.modules.results.router import (
    participation_statuses,
    source_roster,
    stored_grades,
    verify_numbering,
)
from app.modules.users.dependencies import MANAGER_ROLES, Actor, Session, require_role

router = APIRouter(tags=["documents"])
PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
REPORT_LABELS = {
    "pending": "На проверке",
    "signed": "Принят",
    "rejected": "На доработке",
    "not_submitted": "Не загружен",
}
SCHEDULE_LABELS = {"pending": "Ожидает подписи", "signed": "Подписан", "rejected": "Отклонён"}


def options(values):
    return [dict(value=str(v), label=label) for v, label in values.items() if v is not None]


def faculty(actor, roles):
    require_role(actor, roles)
    if not actor.faculty_id:
        raise HTTPException(403, "Не определён факультет")
    return actor.faculty_id


def download(content, name, mime=PDF):
    return Response(
        content,
        media_type=mime,
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


async def stored(key, name):
    if not key:
        raise HTTPException(404, "Документ не загружен")
    return download(
        await run_in_threadpool(read_document, key),
        name or key.split("/")[-1],
        DOCX if key.lower().endswith(".docx") else PDF,
    )


@asynccontextmanager
async def upload_transaction(db):
    """Remove uncommitted objects on write failure, old objects only after commit."""
    created = []
    replaced = []

    async def put(key, content, mime, old=None):
        await run_in_threadpool(write_document, key, content, mime)
        created.append(key)
        if old:
            replaced.append(old)

    cleanup = created
    try:
        async with db.begin():
            yield put
        cleanup = replaced
    finally:
        for key in cleanup:
            try:
                await run_in_threadpool(delete_document, key)
            except Exception:
                logging.getLogger(__name__).exception("Could not remove unused document")


async def upload(file, ext):
    name = (file.filename or "").replace("\\", "/").split("/")[-1]
    expected = DOCX if ext == ".docx" else PDF
    if file.content_type and file.content_type.split(";")[0] not in {
        expected,
        "application/octet-stream",
    }:
        raise HTTPException(415, "Тип файла не соответствует расширению")
    if not name.lower().endswith(ext) or len(name) > 255:
        raise HTTPException(422, f"Ожидается файл {ext}")
    name = (re.sub(r"[^\w -]", "", name[: -len(ext)]).strip(" -_") or "document") + ext
    limit = get_settings().MAX_REPORT_BYTES
    blob = await file.read(limit + 1)
    if not blob or len(blob) > limit:
        raise HTTPException(413, "Пустой или слишком большой файл")
    if ext == ".pdf" and (not blob.startswith(b"%PDF-") or b"%%EOF" not in blob[-1024:]):
        raise HTTPException(422, "Некорректный PDF")
    return name, blob


def parse_grades(blob):
    try:
        with ZipFile(BytesIO(blob)) as archive:
            if (
                len(archive.infolist()) > 512
                or sum(i.file_size for i in archive.infolist()) > 64 * 1024**2
            ):
                raise ValueError
        table = Document(BytesIO(blob)).tables[0]
        if len(table.rows) < 11 or "аттестации" not in table.rows[6].cells[2].text.lower():
            raise ValueError
        students = {}
        for row in list(table.rows)[7:-4]:
            number, name, grade, _ = (" ".join(c.text.split()) for c in row.cells)
            if not number and not name:
                continue
            n = int(number)
            if n <= 0 or n in students or not name or len(name) > 255 or len(grade) > 100:
                raise ValueError
            students[n] = (name, grade)
        return students
    except Exception as exc:
        raise HTTPException(422, "Структура DOCX не соответствует шаблону отчёта") from exc


def assessment_type(values):
    kinds = set()
    for value in values:
        value = value.lower().replace("ё", "е")
        if value in ("зачет", "зачтено", "незачет", "незачтено", "не зачет", "не зачтено"):
            kinds.add("credit")
        elif re.fullmatch(r"[2-5]([.,]0+)?", value):
            kinds.add("exam")
        elif value:
            return "unknown"
    return "mixed" if len(kinds) > 1 else next(iter(kinds), None)


REPORT = """SELECT r.id,t.report_id reportId,t.group_id groupId,t.semester_id semesterId,d.id disciplineId,
    s.semester_year year,s.semester_part part,p.cypher_of_the_direction studyProgramCode,
    g.group_number groupNumber,g.group_number groupName,d.name disciplineName,u.name teacherName,
    dep.id departmentId,dep.name departmentName,dep.faculty_id facultyId,r.status,r.file_path fileKey,
    r.file_name fileName,r.uploaded_at uploadedAt,r.review_comment reviewComment,r.reviewed_at reviewedAt,
    r.done_in_paper_form doneInPaperForm,r.done_in_electronic_form doneInElectronicForm,r.all_done allDone
    ,COALESCE((SELECT o.requires_paper_reports FROM orders o
         WHERE o.semester_id=t.semester_id AND o.status='issued' ORDER BY o.id DESC LIMIT 1),1) requiresPaper
    FROM testing t LEFT JOIN reports r ON r.id=t.report_id JOIN disciplines d ON d.id=t.discipline_id
    JOIN study_groups g ON g.id=t.group_id JOIN study_programs p ON p.id=g.study_program_id
    LEFT JOIN departments dep ON dep.id=d.department_id LEFT JOIN users u ON u.id=r.teacher_id
    JOIN semesters s ON s.id=t.semester_id """
RESPONSIBLE = """ EXISTS(SELECT 1 FROM discipline_teacher dt WHERE dt.discipline_id=t.discipline_id AND dt.responsible_teacher_id=:uid) """


def report_dto(r):
    key = r.pop("fileKey")
    r["fileVersion"] = file_version(key) if key else ""
    r["academicYear"] = academic_year(r.pop("year"), r.pop("part"))
    r["status"] = (r["status"] or "Pending").lower() if key else "not_submitted"
    r["statusLabel"] = REPORT_LABELS.get(r["status"], r["status"])
    for k in ("doneInPaperForm", "doneInElectronicForm", "allDone"):
        if r[k] is not None:
            r[k] = bool(r[k])
    r["paperStatus"] = (
        "not_required"
        if not r.pop("requiresPaper") or r["status"] != "signed"
        else ("submitted" if r["doneInPaperForm"] else "pending")
    )
    r["paperStatusLabel"] = {
        "not_required": "Не требуется",
        "submitted": "Сдан",
        "pending": "Ожидает сдачи",
    }[r["paperStatus"]]
    return r


@router.get("/teacher/reports")
async def teacher_reports(db: Session, actor: Actor):
    require_role(actor, {"teacher"})
    return [
        report_dto(r)
        for r in await rows(
            db, REPORT + " WHERE " + RESPONSIBLE + " ORDER BY t.id DESC", uid=actor.id
        )
    ]


@router.get("/teacher/reports/template")
async def blank(actor: Actor):
    require_role(actor, {"teacher"})
    return download(TEMPLATE.read_bytes(), "Шаблон.docx", DOCX)


@router.get("/teacher/reports/generate")
async def generate(
    groupId: int,
    semesterId: int,
    disciplineId: int,
    request: Request,
    db: Session,
    actor: Actor,
    format: Literal["docx", "pdf"] = "docx",
):
    require_role(actor, {"teacher"})
    t = await one(
        db,
        """SELECT t.id,t.report_id,p.name program_name,p.cypher_of_the_direction program_code,
        g.group_number AS `group`,d.name discipline,dep.name department,f.faculty_name faculty,s.semester_year y,s.semester_part part
        FROM testing t JOIN disciplines d ON d.id=t.discipline_id JOIN study_groups g ON g.id=t.group_id
        JOIN semesters s ON s.id=t.semester_id JOIN study_programs p ON p.id=g.study_program_id
        LEFT JOIN departments dep ON dep.id=d.department_id LEFT JOIN faculties f ON f.id=dep.faculty_id
        WHERE t.group_id=:g AND t.semester_id=:s AND t.discipline_id=:d AND """
        + RESPONSIBLE
        + " ORDER BY t.id LIMIT 1",
        g=groupId,
        s=semesterId,
        d=disciplineId,
        uid=actor.id,
    )
    t.update(academic_year=academic_year(t["y"], t["part"]), previous_teacher=actor.full_name)
    roster = await source_roster(db, groupId)
    results, grades = await stored_grades(db, t["id"], t["report_id"])
    if not roster:
        await db.rollback()
        roster = await fetch_roster(request, actor.id, t["group"])
    verify_numbering(roster, results, grades)
    participation = await participation_statuses(db, t["id"])
    data = [
        dict(
            student=name,
            intermediate_result=grades.get(n, {}).get("assessment_value"),
            testing_result=results.get(n, {}).get("result_value"),
            participation_status=participation.get(n, "PASSED" if n in results else None),
        )
        for n, name in roster.items()
    ]
    render = report_pdf if format == "pdf" else report_docx
    blob = await run_in_threadpool(render, t, data, not (results or grades or participation))
    return download(blob, f"Отчёт.{format}", PDF if format == "pdf" else DOCX)


async def attach(db, actor, rid, file, ext):
    require_role(actor, {"teacher"})
    name, blob = await upload(file, ext)
    parsed = await run_in_threadpool(parse_grades, blob) if ext == ".docx" else {}
    async with upload_transaction(db) as put:
        await protect_report(db, rid)
        t = await one(
            db,
            """SELECT t.id,t.group_id,r.status,r.file_path FROM testing t JOIN reports r ON r.id=t.report_id
            WHERE r.id=:rid AND """
            + RESPONSIBLE
            + " ORDER BY t.id LIMIT 1 FOR UPDATE OF t,r",
            rid=rid,
            uid=actor.id,
        )
        if t["status"] == "Signed":
            raise HTTPException(409, "Нельзя заменить подписанный отчёт")
        uploads = await one(
            db,
            """SELECT COUNT(*) n FROM audit_logs
            WHERE entity_type='report' AND entity_id=:rid AND action='report.upload'""",
            rid=str(rid),
        )
        if uploads["n"] >= 3:
            raise HTTPException(409, "Достигнут лимит в три загрузки отчёта")
        roster = await source_roster(db, t["group_id"])
        if any(roster and roster.get(n) != student for n, (student, _) in parsed.items()):
            raise HTTPException(409, "Список студентов отличается от ведомости")
        key = f"reports/{rid}/{uuid4().hex}{ext}"
        await put(key, blob, DOCX if ext == ".docx" else PDF, t["file_path"])
        await execute(
            db,
            """UPDATE reports SET file_path=:key,file_name=:name,teacher_id=:uid,status='Pending',
            uploaded_at=UTC_TIMESTAMP(6),reviewed_at=NULL,reviewed_by_user_id=NULL,review_comment=NULL,
            done_in_electronic_form=0,done_in_paper_form=0,all_done=0 WHERE id=:rid""",
            key=key,
            name=name,
            uid=actor.id,
            rid=rid,
        )
        await audit(db, actor, "report.upload", "report", rid, following=file_version(key))
        grades = {n: (student, v) for n, (student, v) in parsed.items() if v}
        if grades:
            await execute(db, "DELETE FROM report_assessment_results WHERE report_id=:rid", rid=rid)
            for n, (student, value) in grades.items():
                await execute(
                    db,
                    """INSERT INTO report_assessment_results(report_id,student_number,student_name,assessment_value)
                    VALUES(:rid,:n,:name,:value)""",
                    rid=rid,
                    n=n,
                    name=student,
                    value=value,
                )
            await execute(
                db,
                "UPDATE reports SET assessment_type=:kind WHERE id=:rid",
                rid=rid,
                kind=assessment_type(v for _, v in grades.values()),
            )
        return report_dto(await one(db, REPORT + " WHERE t.id=:tid", tid=t["id"]))


@router.post("/teacher/reports/{rid}/withdraw", status_code=204)
async def withdraw(rid: int, version: str, db: Session, actor: Actor):
    require_role(actor, {"teacher"})
    async with db.begin():
        await protect_report(db, rid)
        report = await one(
            db,
            """SELECT file_path,status FROM reports
            WHERE id=:rid AND teacher_id=:uid FOR UPDATE""",
            rid=rid,
            uid=actor.id,
        )
        key = report["file_path"]
        if not key or report["status"] != "Pending" or file_version(key) != version:
            raise HTTPException(409, "Документ уже изменён или рассмотрен")
        await execute(
            db,
            """UPDATE reports SET file_path=NULL,file_name=NULL,uploaded_at=NULL,
            done_in_electronic_form=0,all_done=0 WHERE id=:rid""",
            rid=rid,
        )
        await audit(db, actor, "report.withdraw", "report", rid, previous=version)
    try:
        await run_in_threadpool(delete_document, key)
    except Exception:
        logging.getLogger(__name__).warning("Не удалось удалить файл отозванного отчёта %s", rid)


@router.post("/teacher/reports/{rid}/upload")
async def attach_docx(rid: int, file: UploadFile, db: Session, actor: Actor):
    return await attach(db, actor, rid, file, ".docx")


@router.post("/reports/upload/{rid}")
async def attach_pdf(rid: int, file: UploadFile, db: Session, actor: Actor):
    return await attach(db, actor, rid, file, ".pdf")


@router.get("/reports/download/{rid}")
async def report_download(rid: int, db: Session, actor: Actor, fileVersion: str | None = None):
    report = await available_report(db, rid, actor)
    key = report["file_path"]
    if fileVersion is not None and (not key or file_version(key) != fileVersion):
        raise HTTPException(409, "Файл обновился")
    name = await one(db, "SELECT file_name FROM reports WHERE id=:rid", rid=rid)
    return await stored(key, name["file_name"])


def report_scope(actor, fid):
    if actor.has_role(MANAGER_ROLES):
        return fid or None
    return faculty(actor, {"rod"})


@router.get("/reports")
async def reports(
    db: Session,
    actor: Actor,
    facultyId: int | None = None,
    departmentId: int | None = None,
    academicYear: str | None = None,
    status: str | None = None,
):
    matches = await rows(
        db,
        REPORT
        + """WHERE r.file_path IS NOT NULL AND (:f IS NULL OR dep.faculty_id=:f)
        AND (:d IS NULL OR dep.id=:d) AND (:status IS NULL OR r.status=:status) ORDER BY r.uploaded_at DESC""",
        f=report_scope(actor, facultyId),
        d=departmentId or None,
        status=status or None,
    )
    return [
        dto
        for dto in map(report_dto, matches)
        if not academicYear or dto["academicYear"] == academicYear
    ]


@router.get("/reports/filters")
async def report_filters(db: Session, actor: Actor, facultyId: int | None = None):
    fid = report_scope(actor, facultyId)
    deps = await rows(
        db, "SELECT id,name FROM departments WHERE :f IS NULL OR faculty_id=:f ORDER BY name", f=fid
    )
    faculties = await rows(
        db,
        "SELECT id,faculty_name name FROM faculties WHERE :all OR id=:f ORDER BY name",
        all=actor.has_role(MANAGER_ROLES),
        f=fid,
    )
    years = [
        academic_year(s["semester_year"], s["semester_part"])
        for s in await rows(db, "SELECT * FROM semesters ORDER BY semester_year DESC")
    ]
    return dict(
        departments=options({d["id"]: d["name"] for d in deps}),
        faculties=options({f["id"]: f["name"] for f in faculties}),
        academicYears=options({y: y for y in years}),
        statuses=options({k: v for k, v in REPORT_LABELS.items() if k != "not_submitted"}),
    )


SCHEDULE = """SELECT d.id,d.faculty_id facultyId,d.semester_id semesterId,s.semester_year semesterYear,
    s.semester_part semesterPart,d.status,d.file_name fileName,d.file_size fileSize,d.uploaded_at uploadedAt,
    d.review_comment reviewComment,d.reviewed_at reviewedAt FROM schedule_documents d JOIN semesters s ON s.id=d.semester_id """


def schedule_dto(r):
    r["status"] = r["status"].lower()
    r["statusLabel"] = SCHEDULE_LABELS[r["status"]]
    r["period"] = semester_label(r["semesterYear"], r["semesterPart"])
    return r


SCHEDULERS = {"rod", "department_responsible"}


@router.get("/schedules")
async def schedules(
    db: Session, actor: Actor, semesterId: int | None = None, status: str | None = None
):
    return [
        schedule_dto(r)
        for r in await rows(
            db,
            SCHEDULE
            + """ WHERE d.faculty_id=:f AND (:s IS NULL OR d.semester_id=:s)
        AND (:status IS NULL OR d.status=:status) ORDER BY d.uploaded_at DESC""",
            f=faculty(actor, {"rod"}),
            s=semesterId,
            status=status,
        )
    ]


@router.get("/schedules/filters")
async def filters(db: Session, actor: Actor):
    faculty(actor, {"rod"})
    return dict(
        semesters=options(
            {
                s["id"]: semester_label(s["semester_year"], s["semester_part"])
                for s in await rows(
                    db, "SELECT * FROM semesters ORDER BY semester_year DESC,semester_part DESC"
                )
            }
        ),
        statuses=options(SCHEDULE_LABELS),
    )


@router.get("/schedules/current")
async def current(semesterId: int, db: Session, actor: Actor):
    result = await rows(
        db,
        SCHEDULE + " WHERE d.faculty_id=:f AND d.semester_id=:s",
        f=faculty(actor, SCHEDULERS),
        s=semesterId,
    )
    return schedule_dto(result[0]) if result else Response(status_code=204)


@router.get("/schedules/download/{doc_id}")
async def download_schedule(doc_id: int, db: Session, actor: Actor):
    doc = await one(
        db,
        "SELECT file_key,file_name FROM schedule_documents WHERE id=:id AND faculty_id=:f",
        id=doc_id,
        f=faculty(actor, SCHEDULERS),
    )
    return await stored(doc["file_key"], doc["file_name"])


@router.post("/schedules")
async def upload_schedule(db: Session, actor: Actor, file: UploadFile, semesterId: int = Form(...)):
    fid = faculty(actor, SCHEDULERS)
    name, blob = await upload(file, ".pdf")
    async with upload_transaction(db) as put:
        await lock_plan(db)
        await ensure_open(db, semesterId)
        await one(db, "SELECT id FROM semesters WHERE id=:s FOR UPDATE", s=semesterId)
        existing = await rows(
            db,
            "SELECT status,file_key FROM schedule_documents WHERE faculty_id=:f AND semester_id=:s FOR UPDATE",
            f=fid,
            s=semesterId,
        )
        if existing and existing[0]["status"] == "Signed":
            raise HTTPException(409, "График подписан")
        key = f"schedules/{fid}/{semesterId}/{uuid4().hex}.pdf"
        await put(key, blob, PDF, existing[0]["file_key"] if existing else None)
        await execute(
            db,
            """INSERT INTO schedule_documents(faculty_id,semester_id,file_key,file_name,file_size,uploaded_at,uploaded_by_user_id,status)
            VALUES(:f,:s,:key,:name,:size,UTC_TIMESTAMP(6),:uid,'Pending') ON DUPLICATE KEY UPDATE file_key=:key,file_name=:name,
            file_size=:size,uploaded_at=UTC_TIMESTAMP(6),uploaded_by_user_id=:uid,status='Pending',review_comment=NULL,
            reviewed_at=NULL,reviewed_by_user_id=NULL""",
            f=fid,
            s=semesterId,
            key=key,
            name=name,
            size=len(blob),
            uid=actor.id,
        )
        return await current(semesterId, db, actor)


@router.get("/schedules/entries")
async def schedule(
    db: Session, actor: Actor, semesterId: int = 0, facultyId: int = 0, approved: bool = False
):
    fid = facultyId if actor.has_role(MANAGER_ROLES) else faculty(actor, SCHEDULERS)
    return await rows(
        db,
        """SELECT t.id,g.group_number groupName,p.name programName,d.name disciplineName,
        f.faculty_name facultyName,dep.name departmentName,DATE(t.scheduled_date) date,
        TIME_FORMAT(t.scheduled_time,'%H:%i:%s') time,t.room,t.lms_url lmsUrl,
        (SELECT GROUP_CONCAT(u.name ORDER BY u.name SEPARATOR ', ') FROM testing_teacher_approval a
         JOIN users u ON u.id=a.teacher_id WHERE a.testing_id=t.id) teacherName
        FROM testing t JOIN study_groups g ON g.id=t.group_id JOIN study_programs p ON p.id=g.study_program_id
        JOIN disciplines d ON d.id=t.discipline_id JOIN departments dep ON dep.id=p.department_id
        JOIN faculties f ON f.id=dep.faculty_id WHERE (:f=0 OR f.id=:f) AND (:s=0 OR t.semester_id=:s)
        AND COALESCE(t.status,'') NOT IN ('cancelled','canceled')
        AND (:approved=0 OR (t.scheduled_date IS NOT NULL AND t.scheduled_time IS NOT NULL
            AND EXISTS (SELECT 1 FROM testing_teacher_approval a WHERE a.testing_id=t.id)
            AND NOT EXISTS (SELECT 1 FROM testing_teacher_approval a WHERE a.testing_id=t.id
                            AND COALESCE(a.status,'')<>'approved')))
        ORDER BY g.group_number,t.scheduled_date,t.scheduled_time""",
        f=fid,
        s=semesterId,
        approved=approved,
    )


@router.get("/schedules/pdf")
async def pdf(db: Session, actor: Actor, semesterId: int = 0, facultyId: int = 0):
    tests = await schedule(db, actor, semesterId, facultyId, approved=True)
    data = [
        [
            str(i),
            r["groupName"],
            r["programName"],
            r["disciplineName"],
            r["departmentName"],
            r["teacherName"] or "",
            f"{r['date'] or ''} {r['time'] or ''}",
            r["room"] or r["lmsUrl"] or "",
        ]
        for i, r in enumerate(tests, 1)
    ]
    return download(
        await run_in_threadpool(
            schedule_pdf, "График проверки остаточных знаний", data, actor.full_name
        ),
        "График.pdf",
    )
