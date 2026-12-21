from datetime import date
from types import SimpleNamespace
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from app.api.common import editable, latest, manager, page, record
from app.db.queries import execute, one
from app.modules.orders.documents import order_pdf
from app.modules.orders.models import Order, OrderNumberSequence
from app.modules.orders.schemas import OrderCalendar, OrderCreate
from app.modules.orders.service import EMPTY_DATE, order_calendar, validate_publication
from app.modules.periods.service import calendar
from app.modules.reports.files import PDF, stored, upload_transaction
from app.modules.users.identity import MANAGER_ROLES, Actor, Session, require_role

router = APIRouter()
FIELDS = dict(
    seminarDate="online_seminar_date",
    eventsStartDate="testing_start_date",
    eventsEndDate="testing_end_date",
    bossControl="education_control_department_head",
    bossMethod="educational_methodical_center_head",
    checkSummaryDate="inspection_summary_deadline",
    surveySummaryDate="survey_summary_deadline",
    electronicReportDeadline="electronic_report_deadline",
    paperReportDeadline="paper_report_deadline",
    testingStartDate="testing_stage_start_date",
    testingEndDate="testing_stage_end_date",
    surveyStartDate="survey_start_date",
    surveyEndDate="survey_end_date",
    preparationStartDate="preparation_start_date",
    preparationEndDate="preparation_end_date",
    resultsProcessingStartDate="results_processing_start_date",
)


@router.get("/orders/calendar")
async def get_order_calendar(
    db: Session, actor: Actor, period_id: int = Query(gt=0)
) -> OrderCalendar:
    require_role(actor, MANAGER_ROLES | {"teacher"})
    return await order_calendar(db, period_id)


@router.get("/orders")
async def orders(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    manager(actor)
    periods = await calendar(db)
    drafts = await latest(db, "py.draft")
    result = []
    for r in (await db.execute(select(Order.__table__).order_by(Order.id.desc()))).mappings():
        p = periods[r["semester_id"]]
        draft = r["status"] == "draft"
        details = {
            k: str(r[v]) for k, v in FIELDS.items() if r[v] and not (draft and r[v] == EMPTY_DATE)
        }
        if not draft:
            for side in ("Start", "End"):
                details.setdefault(f"testing{side}Date", details.get(f"events{side}Date", ""))
        number = r["number"]
        order_date = r["order_date"]
        if draft and order_date == EMPTY_DATE:
            order_date = None
        # Earlier versions filled missing dates with the order date.
        legacy = drafts.get(r["id"]) if draft else None
        if legacy:
            details = {k: v for k, v in legacy.items() if not k.startswith("__")}
            if "__orderNumber" in legacy:
                number = legacy["__orderNumber"] or None
            if "__orderDate" in legacy:
                order_date = legacy["__orderDate"] or None
        details["paperReportsRequired"] = str(bool(r["requires_paper_reports"])).lower()
        result.append(
            dict(
                id=r["id"],
                title=r["name"],
                number=number,
                period_id=p["id"],
                date=order_date,
                draft=draft,
                semester="Осень" if p["semester"] == 1 else "Весна",
                year=p["academic_year"],
                details=details,
            )
        )
    return page(result, offset, limit)


def order_values(data: OrderCreate, paper_required: bool) -> dict:
    table = Order.__table__
    values = {}
    for field, column in FIELDS.items():
        value = data.details.get(field)
        if field.startswith("boss"):
            values[column] = value or ""
        else:
            parsed = date.fromisoformat(value) if value else None
            if parsed and parsed <= EMPTY_DATE:
                raise HTTPException(422, "Некорректная дата мероприятия")
            values[column] = parsed or (None if table.c[column].nullable else EMPTY_DATE)
    if data.date and data.date <= EMPTY_DATE:
        raise HTTPException(422, "Некорректная дата приказа")
    values.update(
        name=data.title,
        number=data.number,
        order_date=data.date or EMPTY_DATE,
        semester_id=data.period_id,
        requires_paper_reports=paper_required,
        status="draft" if data.draft else "issued",
    )
    return values


@router.post("/orders")
@router.put("/orders/{oid}")
async def save(data: OrderCreate, db: Session, actor: Actor, oid: int | None = None):
    manager(actor)
    async with upload_transaction(db) as put:
        if not data.period_id:
            raise HTTPException(422, "Выберите семестр")
        await editable(db, data.period_id, planning=True)
        period = (await calendar(db))[data.period_id]
        if oid is not None:
            order = await db.get(Order, oid, with_for_update=True)
            if order is None:
                raise HTTPException(404, "Приказ не найден")
        else:
            order = Order(
                created_at=func.utc_timestamp(),
                created_by_user_id=actor.id,
                creation_token=uuid4().hex,
            )
        issued = order.status == "issued"
        if issued:
            if data.draft:
                raise HTTPException(409, "Нельзя вернуть опубликованный приказ в черновики")
            if not actor.has_role({"lpr"}):
                raise HTTPException(403, "Изменять опубликованный приказ может только ЛПР")
        data.details["paperReportsRequired"] = str(period["paper_reports_required"]).lower()
        if not data.draft:
            validate_publication(data, period)
        values = order_values(data, period["paper_reports_required"])
        # An edit changes only the card. Leave the issued file columns untouched.
        if data.draft:
            values.update(file_key="", file_size=0)
        elif not issued:
            blob = await run_in_threadpool(
                order_pdf, SimpleNamespace(**data.model_dump(mode="json"))
            )
            pdf_key = f"orders/{uuid4().hex}.pdf"
            await put(pdf_key, blob, PDF)
            values.update(file_key=pdf_key, file_size=len(blob))
        if not data.draft and data.number.isdecimal():
            if int(data.number) > 2**63 - 1:
                raise HTTPException(422, "Слишком большой номер приказа")
            await db.execute(
                update(OrderNumberSequence)
                .where(OrderNumberSequence.id == 1)
                .values(
                    last_number=func.greatest(OrderNumberSequence.last_number, int(data.number))
                )
            )
        for field, value in values.items():
            setattr(order, field, value)
        db.add(order)
        try:
            await db.flush()
        except IntegrityError as exc:
            if "IX_orders_number" in str(exc.orig):
                raise HTTPException(409, "Этот номер приказа уже занят") from exc
            raise
        if oid is not None and data.draft:
            # Supersede any legacy draft snapshot. All fields now live in orders.
            await record(db, actor, "py.draft", "order", order.id, {})
        oid = order.id
        await record(db, actor, "order.save", "order", oid)
    return dict(id=oid, **data.model_dump())


@router.get("/orders/{oid}/file")
async def file(oid: int, db: Session, actor: Actor):
    manager(actor)
    r = await one(db, "SELECT file_key FROM orders WHERE id=:i AND status='issued'", i=oid)

    key = r["file_key"] or ""
    return await stored(key, "order.pdf")


@router.delete("/orders/{oid}")
async def delete(oid: int, db: Session, actor: Actor):
    manager(actor)
    if not (await execute(db, "DELETE FROM orders WHERE id=:i AND status='draft'", i=oid)).rowcount:
        raise HTTPException(409, "Приказ недоступен")
    await db.commit()
