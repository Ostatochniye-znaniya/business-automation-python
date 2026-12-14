from types import SimpleNamespace
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from starlette.concurrency import run_in_threadpool

from app.db.queries import execute, one, rows
from app.db.tables import metadata
from app.ef.catalog import calendar
from app.ef.common import editable, latest, manager, page, record
from app.ef.documents import PDF, stored, upload_transaction
from app.ef.identity import Actor, Session
from app.modules.orders.documents import order_pdf
from app.modules.orders.schemas import OrderCreate
from app.modules.orders.service import OrderService

router = APIRouter()
FIELDS = dict(
    bossControl="education_control_department_head",
    bossMethod="educational_methodical_center_head",
    checkSummaryDate="inspection_summary_deadline",
    surveySummaryDate="survey_summary_deadline",
    electronicReportDeadline="electronic_report_deadline",
    paperReportDeadline="paper_report_deadline",
    testingStartDate="testing_start_date",
    testingEndDate="testing_end_date",
    surveyStartDate="survey_start_date",
    surveyEndDate="survey_end_date",
    preparationStartDate="preparation_start_date",
    preparationEndDate="preparation_end_date",
    resultsProcessingStartDate="results_processing_start_date",
)


@router.get("/orders")
async def orders(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    manager(actor)
    periods = await calendar(db)
    drafts = await latest(db, "py.draft")
    result = []
    for r in await rows(db, "SELECT * FROM orders ORDER BY id DESC"):
        p = periods[r["semester_id"]]
        details = {k: str(r[v] or "") for k, v in FIELDS.items()}
        details["paperReportsRequired"] = str(bool(r["requires_paper_reports"])).lower()
        if r["status"] == "draft":
            details = drafts.get(r["id"], details)
        result.append(
            dict(
                id=r["id"],
                title=r["name"],
                number=r["number"],
                period_id=p["id"],
                date=r["order_date"],
                draft=r["status"] == "draft",
                semester="Осень" if p["semester"] == 1 else "Весна",
                year=p["academic_year"],
                details=details,
            )
        )
    return page(result, offset, limit)


@router.post("/orders")
@router.put("/orders/{oid}")
async def save(data: OrderCreate, db: Session, actor: Actor, oid: int | None = None):
    manager(actor)
    table = metadata.tables["orders"]
    async with upload_transaction(db) as put:
        if not data.period_id:
            raise HTTPException(422, "Выберите семестр")
        await editable(db, data.period_id, planning=True)
        p = (await calendar(db))[data.period_id]
        old = await one(db, "SELECT * FROM orders WHERE id=:i FOR UPDATE", i=oid) if oid else None
        if old and old["status"] != "draft" and actor.role != "lpr":
            raise HTTPException(403, "Изменять опубликованный приказ может только ЛПР")
        key = ""
        blob = b""
        if not data.draft and (not old or old["status"] == "draft"):
            OrderService.validate_publication(data, SimpleNamespace(**p))
            data.details["paperReportsRequired"] = str(
                data.details.get("paperReportsRequired") == "true"
            ).lower()
            blob = await run_in_threadpool(
                order_pdf, SimpleNamespace(**data.model_dump(mode="json"))
            )
            key = f"orders/{uuid4().hex}.pdf"
            await put(key, blob, PDF)
            if data.number.isdecimal():
                await execute(
                    db,
                    "UPDATE order_number_sequence SET last_number=GREATEST(last_number,:n) WHERE id=1",
                    n=int(data.number),
                )
        values = {
            v: data.details.get(k)
            or (None if table.c[v].nullable else "" if k.startswith("boss") else data.date)
            for k, v in FIELDS.items()
        }
        values.update(
            name=data.title,
            number=data.number or None,
            order_date=data.date,
            semester_id=data.period_id,
            requires_paper_reports=data.details.get("paperReportsRequired") == "true",
            file_key=key or (old["file_key"] if old else ""),
            file_size=len(blob) if blob else (old["file_size"] if old else 0),
            status="draft" if data.draft else "issued",
            testing_stage_start_date=values["testing_start_date"],
            testing_stage_end_date=values["testing_end_date"],
        )
        if oid:
            await db.execute(table.update().where(table.c.id == oid).values(**values))
        else:
            from sqlalchemy import func

            oid = (
                await db.execute(
                    table.insert().values(
                        **values,
                        created_at=func.utc_timestamp(),
                        created_by_user_id=actor.id,
                        creation_token=uuid4().hex,
                    )
                )
            ).lastrowid
        if data.draft:
            await record(db, actor, "py.draft", "order", oid, data.details)
        await record(db, actor, "order.save", "order", oid)
    return dict(id=oid, **data.model_dump())


@router.get("/orders/{oid}/file")
async def file(oid: int, db: Session, actor: Actor):
    manager(actor)
    r = await one(db, "SELECT file_key FROM orders WHERE id=:i AND status='issued'", i=oid)
    return await stored(r["file_key"], "order.pdf")


@router.delete("/orders/{oid}")
async def delete(oid: int, db: Session, actor: Actor):
    manager(actor)
    if not (await execute(db, "DELETE FROM orders WHERE id=:i AND status='draft'", i=oid)).rowcount:
        raise HTTPException(409, "Приказ недоступен")
    await db.commit()
