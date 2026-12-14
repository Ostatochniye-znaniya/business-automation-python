import json
import logging
import re
from contextlib import asynccontextmanager
from datetime import timedelta
from hashlib import sha256
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.db.queries import execute, one, rows
from app.ef.analytical_report import export_analytical_report
from app.ef.catalog import calendar
from app.ef.common import editable, latest, manager, page, record
from app.ef.identity import DEAN_ROLES, MANAGER_ROLES, Actor, Session, require_role, role_code
from app.ef.statements import participation_statuses, source_roster, stored_grades, verify_numbering
from app.ef.workflow import check, checks
from app.integrations.student_directory import fetch_roster
from app.modules.reports.documents import csv_bytes, report_docx, report_pdf, schedule_pdf
from app.modules.reports.schemas import FacultyScheduleReview, ReportMetadata, ReviewSave
from app.modules.reports.storage import delete_document, read_document, write_document

router = APIRouter()
PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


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


@router.get("/exports/report/{tid}.{ext}")
async def export_report(
    tid: int, ext: str, request: Request, db: Session, actor: Actor, template: bool = False
):
    if ext not in {"pdf", "docx"}:
        raise HTTPException(404)
    r = await check(db, actor, tid=tid)
    names = await source_roster(db, r["group_id"])
    results, assessments = await stored_grades(db, tid, r["report_id"])
    statuses = await participation_statuses(db, tid)
    if not names and get_settings().SHARED_STUDENT_DIRECTORY_URL:
        names = await fetch_roster(request, actor.id, r["group_name"])
    if not template:
        verify_numbering(names, results, assessments)
    data = [
        dict(
            student=name,
            intermediate_result=assessments.get(i, {}).get("assessment_value"),
            testing_result=results.get(i, {}).get("result_value"),
            participation_status=statuses.get(i, "PASSED" if i in results else "ABSENT"),
        )
        for i, name in names.items()
    ]
    ctx = dict(
        r,
        academic_year=(await calendar(db))[r["period_id"]]["academic_year"],
        group=r["group_name"],
        department=r["department_name"],
        faculty=r["faculty_name"],
        discipline=r["discipline_name"],
        previous_teacher=r["previous_teacher_name"],
    )
    content = await run_in_threadpool(
        report_pdf if ext == "pdf" else report_docx, ctx, data, template
    )
    return download(content, "report." + ext, PDF if ext == "pdf" else DOCX)


@router.get("/exports/summary/{pid}.csv")
async def summary_csv(pid: int, db: Session, actor: Actor):
    data = await checks(db, actor, pid)
    return download(
        csv_bytes(
            ["Группа", "Дисциплина", "Преподаватель", "Статус"],
            [
                [r["group_name"], r["discipline_name"], r["teacher_name"], r["final_status"]]
                for r in data
            ],
        ),
        "summary.csv",
        "text/csv",
    )


@router.get("/exports/summary/{pid}.pdf")
async def summary_pdf(pid: int, db: Session, actor: Actor):
    content = await export_analytical_report(db, actor, pid)
    return download(content, f"analytical-report-{pid}.pdf")


async def schedule_signatory(db: Session, faculty_id: int) -> str:
    faculty = await one(db, "SELECT faculty_name FROM faculties WHERE id=:id", id=faculty_id)
    name = faculty["faculty_name"]
    candidates = await rows(
        db,
        """SELECT u.name, r.role_name, s.status_name
           FROM users u
           JOIN user_role ur ON ur.user_id=u.id
           JOIN roles r ON r.id=ur.role_id
           LEFT JOIN statuses s ON s.id=u.status_id
           WHERE u.faculty_id=:id
           ORDER BY u.id""",
        id=faculty_id,
    )
    for candidate in candidates:
        status = (candidate["status_name"] or "").strip().casefold()
        full_name = (candidate["name"] or "").strip()
        if not full_name or status not in {"", "активен", "active"}:
            continue
        if role_code(candidate["role_name"]) in DEAN_ROLES:
            position = "Директор института" if re.search(r"\bинститут\b", name, re.I) else "Декан"
            return f"{position} __________________ / {full_name}"
    raise HTTPException(422, f"Для подразделения «{name}» не задан подписант графика")


@router.get("/exports/schedule/{pid}.pdf")
async def schedule(pid: int, db: Session, actor: Actor, department_id: int | None = None):
    data = []
    records = await checks(db, actor, pid)
    signatory = "Декан / Директор __________________"
    if department_id is not None:
        signatory = await schedule_signatory(db, department_id)
    for r in records:
        if department_id is not None and r["faculty_id"] != department_id:
            continue
        if r["scheduled_at"] and r["status"] != "CANCELLED":
            teachers = [
                assignment["teacher_name"]
                for assignment in r["assignments"]
                if assignment["agreement_status"] == "AGREED" and assignment["teacher_name"]
            ]
            if not r["assignments"] and r["teacher_name"]:
                teachers.append(r["teacher_name"])
            data.append(
                [
                    str(len(data) + 1),
                    r["group_name"],
                    r["program_name"] or "",
                    r["discipline_name"],
                    r["department_name"] or "",
                    ", ".join(teachers),
                    (r["scheduled_at"] + timedelta(hours=3)).strftime("%d.%m.%Y %H:%M"),
                    r["room"] or "",
                ]
            )
    return download(
        await run_in_threadpool(
            schedule_pdf,
            "График проверки остаточных знаний",
            data,
            signatory,
        ),
        "schedule.pdf",
    )


@router.get("/recommendations/export")
async def export_plan(
    period_id: int,
    db: Session,
    actor: Actor,
    faculty_id: int | None = None,
    study_program_id: int | None = None,
):
    from io import BytesIO

    from openpyxl import Workbook

    manager(actor)
    data = await rows(
        db,
        """SELECT g.group_number,p.name,f.faculty_name FROM recommendation_history h JOIN study_groups g ON g.id=h.study_group_id
      JOIN study_programs p ON p.id=g.study_program_id JOIN departments d ON d.id=p.department_id JOIN faculties f ON f.id=d.faculty_id
      WHERE h.semester_id=:s AND (:f IS NULL OR :f=f.id) AND (:p IS NULL OR :p=p.id)""",
        s=period_id,
        f=faculty_id,
        p=study_program_id,
    )

    def render():
        book = Workbook()
        book.active.append(["Группа", "Направление", "Факультет"])
        for r in data:
            book.active.append(["'" + v if v.startswith("=") else v for v in r.values()])
        stream = BytesIO()
        book.save(stream)
        return stream.getvalue()

    return download(
        await run_in_threadpool(render),
        "recommendations.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


async def report(db, actor, rid, teacher=True):
    if teacher:
        require_role(actor, {"teacher"})
    await one(db, "SELECT id FROM reports WHERE id=:r FOR UPDATE", r=rid)
    r = await check(db, actor, rid=rid)
    await editable(db, r["period_id"])
    if teacher and (r["teacher_id"] != actor.id or r["review_status"] == "Signed"):
        raise HTTPException(403, "Нельзя изменять этот отчёт")
    return r


@router.post("/report-workflow/testing/{tid}")
async def create(tid: int, db: Session, actor: Actor):
    require_role(actor, {"teacher"})
    r = await check(db, actor, tid=tid)
    await editable(db, r["period_id"])
    t = await one(db, "SELECT report_id FROM testing WHERE id=:i FOR UPDATE", i=tid)
    if t["report_id"]:
        raise HTTPException(409, "Отчёт уже есть")
    rid = (
        await execute(
            db,
            "INSERT INTO reports(teacher_id,discipline_id,status) VALUES(:u,:d,'Draft')",
            u=actor.id,
            d=r["discipline_id"],
        )
    ).lastrowid
    await execute(db, "UPDATE testing SET report_id=:r WHERE id=:i", i=tid, r=rid)
    await db.commit()
    return dict(id=rid)


@router.get("/report-workflow/{rid}/file")
async def file_read(rid: int, db: Session, actor: Actor):
    r = await check(db, actor, rid=rid)
    return await stored(r["file_path"], None)


@router.post("/report-workflow/{rid}/file")
async def file_write(rid: int, file: UploadFile, db: Session, actor: Actor):
    from io import BytesIO
    from zipfile import BadZipFile, ZipFile

    ext = ".docx" if (file.filename or "").lower().endswith(".docx") else ".pdf"
    name, blob = await upload(file, ext)
    if ext == ".docx":
        try:
            with ZipFile(BytesIO(blob)) as z:
                z.getinfo("word/document.xml")
        except (BadZipFile, KeyError) as exc:
            raise HTTPException(422, "Некорректный DOCX") from exc
    async with upload_transaction(db) as put:
        r = await report(db, actor, rid)
        if r["review_status"] == "Pending" and r["file_path"]:
            raise HTTPException(409, "Сначала отзовите отчёт")
        if (
            await one(
                db,
                "SELECT COUNT(*) n FROM audit_logs WHERE entity_type='report' AND action='report.upload' AND entity_id=:i",
                i=str(rid),
            )
        )["n"] >= 3:
            raise HTTPException(409, "Лимит загрузок исчерпан")
        key = f"reports/{rid}/{uuid4().hex}{ext}"
        await put(key, blob, DOCX if ext == ".docx" else PDF, r["file_path"])
        await execute(
            db,
            "UPDATE reports SET file_path=:k,file_name=:n,status='Pending',uploaded_at=UTC_TIMESTAMP(6),review_comment=NULL WHERE id=:r",
            k=key,
            n=name,
            r=rid,
        )
        await record(db, actor, "report.upload", "report", rid)
    return dict(id=rid)


@router.post("/report-workflow/{rid}/withdraw")
async def withdraw(rid: int, db: Session, actor: Actor):
    r = await report(db, actor, rid)
    if r["review_status"] != "Pending":
        raise HTTPException(409, "Нет отправленного отчёта")
    await execute(db, "UPDATE reports SET status='Draft' WHERE id=:r", r=rid)
    await db.commit()
    return dict(id=rid)


@router.delete("/report-workflow/{rid}")
async def remove(rid: int, db: Session, actor: Actor):
    r = await report(db, actor, rid)
    if r["review_status"] not in {"Draft", "Rejected", None} or await rows(
        db, "SELECT student_number FROM report_assessment_results WHERE report_id=:r LIMIT 1", r=rid
    ):
        raise HTTPException(409, "Отчёт уже используется")
    if len(await rows(db, "SELECT id FROM testing WHERE report_id=:r FOR UPDATE", r=rid)) != 1:
        raise HTTPException(409, "Общий отчёт")
    await execute(db, "UPDATE testing SET report_id=NULL WHERE report_id=:r", r=rid)
    await execute(db, "DELETE FROM reports WHERE id=:r", r=rid)
    await db.commit()
    if r["file_path"]:
        await run_in_threadpool(delete_document, r["file_path"])


@router.put("/report-workflow/{rid}/metadata")
async def metadata(rid: int, data: ReportMetadata, db: Session, actor: Actor):
    await report(db, actor, rid)
    extra = (await latest(db, "py.report")).get(rid, {})
    extra.update(data.model_dump())
    await record(db, actor, "py.report", "report", rid, extra)
    await db.commit()
    return extra


@router.get("/report-workflow/{rid}/history")
async def history(rid: int, db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    await check(db, actor, rid=rid)
    events = await rows(
        db,
        "SELECT id,actor_name author_name,actor_user_id author_id,created_at,new_state FROM audit_logs WHERE action='py.review' AND entity_id=:r ORDER BY id DESC",
        r=str(rid),
    )
    for e in events:
        e.update(json.loads(e.pop("new_state")))
    return page(events, offset, limit)


@router.put("/report-workflow/{rid}/review/{version}")
async def review(rid: int, version: str, data: ReviewSave, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES | {"rod"})
    r = await report(db, actor, rid, False)
    if not data.approved and not data.comment:
        raise HTTPException(422, "Укажите замечание")
    if version == "electronic" and r["review_status"] == "Pending" and r["has_file"]:
        await execute(
            db,
            """UPDATE reports SET status=:s,review_comment=:c,reviewed_at=UTC_TIMESTAMP(6),reviewed_by_user_id=:u,
            is_correct=:ok,done_in_electronic_form=:ok,all_done=:ok AND (:paper=0 OR done_in_paper_form=1) WHERE id=:r""",
            s="Signed" if data.approved else "Rejected",
            c=data.comment,
            u=actor.id,
            ok=int(data.approved),
            r=rid,
            paper=int(r["paper_reports_required"]),
        )
    elif version == "paper" and r["review_status"] == "Signed" and r["paper_reports_required"]:
        manager(actor)
        await execute(
            db,
            "UPDATE reports SET done_in_paper_form=:ok,all_done=:ok WHERE id=:r",
            ok=int(data.approved),
            r=rid,
        )
        extra = (await latest(db, "py.report")).get(rid, {})
        extra.update(
            paper_status="APPROVED" if data.approved else "REJECTED", paper_comment=data.comment
        )
        await record(db, actor, "py.report", "report", rid, extra)
    else:
        raise HTTPException(409, "Проверьте статус отчёта")
    await record(db, actor, "py.review", "report", rid, dict(version=version, **data.model_dump()))
    await db.commit()
    return dict(id=rid)


def schedule_scope(actor, fac, roles):
    require_role(actor, MANAGER_ROLES | roles)
    if not actor.has_role(MANAGER_ROLES) and actor.faculty_id != fac:
        raise HTTPException(403, "Другой факультет")


async def current(db, fac, pid, lock=False):
    r = await one(
        db,
        "SELECT * FROM schedule_documents WHERE faculty_id=:f AND semester_id=:s"
        + (" FOR UPDATE" if lock else ""),
        f=fac,
        s=pid,
    )
    return dict(
        id=r["id"],
        faculty_id=fac,
        period_id=pid,
        version=sha256(r["file_key"].encode()).hexdigest(),
        status={"Pending": "SUBMITTED", "Signed": "APPROVED", "Rejected": "REJECTED"}.get(
            r["status"], r["status"]
        ),
        comment=r["review_comment"],
        file_key=r["file_key"],
    )


BASE = "/report-workflow/schedules/{fac}/{pid}"


@router.get(BASE)
async def schedule_info(fac: int, pid: int, db: Session, actor: Actor):
    schedule_scope(actor, fac, {"rod", "department_responsible"})
    return await current(db, fac, pid)


@router.get(BASE + "/file")
async def schedule_download(
    fac: int, pid: int, db: Session, actor: Actor, version: str | None = None
):
    item = await schedule_info(fac, pid, db, actor)
    if version and version != item["version"]:
        raise HTTPException(409, "График обновлён")
    return await stored(item["file_key"], "schedule.pdf")


@router.post(BASE + "/file")
async def schedule_upload(fac: int, pid: int, db: Session, actor: Actor, file: UploadFile):
    schedule_scope(actor, fac, {"department_responsible"})
    name, blob = await upload(file, ".pdf")
    async with upload_transaction(db) as put:
        await editable(db, pid)
        await one(db, "SELECT id FROM faculties WHERE id=:i FOR UPDATE", i=fac)
        old = await rows(
            db,
            "SELECT file_key,status FROM schedule_documents WHERE faculty_id=:f AND semester_id=:p FOR UPDATE",
            f=fac,
            p=pid,
        )
        if old and old[0]["status"] != "Rejected":
            raise HTTPException(409, "График уже загружен")
        key = f"schedules/{uuid4().hex}.pdf"
        await put(key, blob, PDF, old[0]["file_key"] if old else None)
        await execute(
            db,
            """INSERT INTO schedule_documents(faculty_id,semester_id,file_key,file_name,file_size,uploaded_at,uploaded_by_user_id,status)
            VALUES(:f,:s,:k,:n,:size,UTC_TIMESTAMP(6),:u,'Pending')
            ON DUPLICATE KEY UPDATE file_key=:k,file_name=:n,file_size=:size,uploaded_at=UTC_TIMESTAMP(6),uploaded_by_user_id=:u,status='Pending',review_comment=NULL,reviewed_at=NULL,reviewed_by_user_id=NULL""",
            f=fac,
            s=pid,
            k=key,
            n=name,
            size=len(blob),
            u=actor.id,
        )
    return await current(db, fac, pid)


@router.put(BASE + "/review")
async def schedule_review(
    fac: int, pid: int, db: Session, actor: Actor, data: FacultyScheduleReview
):
    schedule_scope(actor, fac, {"rod"})
    await editable(db, pid)
    item = await current(db, fac, pid, True)
    if item["version"] != data.version or item["status"] != "SUBMITTED":
        raise HTTPException(409, "График изменился")
    if not data.approved and not data.comment:
        raise HTTPException(422, "Укажите замечание")
    await execute(
        db,
        "UPDATE schedule_documents SET status=:a,review_comment=:c,reviewed_at=UTC_TIMESTAMP(6),reviewed_by_user_id=:u WHERE id=:i",
        a="Signed" if data.approved else "Rejected",
        c=data.comment,
        u=actor.id,
        i=item["id"],
    )
    await db.commit()
    return await current(db, fac, pid)
