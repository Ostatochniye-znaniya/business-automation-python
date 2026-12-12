from datetime import date
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from starlette.concurrency import run_in_threadpool

from app.db.queries import academic_year, audit, ensure_open, execute, lock_plan, one, rows
from app.modules.orders.documents import order_pdf
from app.modules.reports.router import PDF, stored, upload_transaction
from app.modules.users.dependencies import MANAGER_ROLES, Actor, Session, require_role

router = APIRouter(tags=["orders"])


class Order(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, str_strip_whitespace=True)
    order_date: date
    semester_id: int
    status: Literal["draft", "issued"]
    testing_start_date: date
    testing_end_date: date
    education_control_department_head: str = Field(min_length=1, max_length=200)
    educational_methodical_center_head: str = Field(min_length=1, max_length=200)
    inspection_summary_deadline: date
    survey_summary_deadline: date
    requires_paper_reports: bool
    paper_report_deadline: date | None = None
    electronic_report_deadline: date
    preparation_start_date: date
    preparation_end_date: date
    testing_stage_start_date: date
    testing_stage_end_date: date
    results_processing_start_date: date
    survey_start_date: date
    survey_end_date: date
    online_seminar_date: date

    def validate_order(self):
        if not self.requires_paper_reports:
            self.paper_report_deadline = None
        elif not self.paper_report_deadline:
            raise HTTPException(422, "Укажите срок сдачи бумажных отчётов")
        for key, value in self.model_dump().items():
            if (
                key != "order_date"
                and isinstance(value, date)
                and not self.testing_start_date <= value <= self.testing_end_date
            ):
                raise HTTPException(422, "Все этапы должны входить в общий период проверки")
        if not (
            self.preparation_start_date
            <= self.preparation_end_date
            <= self.testing_stage_start_date
            <= self.testing_stage_end_date
            <= self.results_processing_start_date
            <= self.inspection_summary_deadline
            and self.survey_start_date <= self.survey_end_date <= self.survey_summary_deadline
        ):
            raise HTTPException(422, "Проверьте последовательность этапов")


TITLE = "О проведении проверки остаточных знаний обучающихся"
SELECT = """SELECT o.*,s.semester_year,s.semester_part,u.name created_by_name FROM orders o
    JOIN semesters s ON s.id=o.semester_id LEFT JOIN users u ON u.id=o.created_by_user_id """


def dto(r):
    data = {
        to_camel(k): r[k]
        for k in (
            *Order.model_fields,
            "id",
            "name",
            "number",
            "file_size",
            "created_at",
            "created_by_user_id",
            "created_by_name",
        )
    }
    data["requiresPaperReports"] = bool(data["requiresPaperReports"])
    data["semester"] = dict(
        id=r["semester_id"], semesterYear=r["semester_year"], semesterPart=r["semester_part"]
    )
    return data


async def issue(db, actor, order, put, prior=None):
    order.validate_order()
    await ensure_open(db, order.semester_id)
    s = await one(db, "SELECT * FROM semesters WHERE id=:id", id=order.semester_id)
    number = None
    if order.status == "issued":
        seq = await one(db, "SELECT last_number FROM order_number_sequence WHERE id=1 FOR UPDATE")
        maximum = await one(
            db,
            "SELECT MAX(CAST(number AS UNSIGNED)) n FROM orders WHERE number REGEXP '^[0-9]+(-ОД)?$'",
        )
        n = max(seq["last_number"], maximum["n"] or 0) + 1
        await execute(db, "UPDATE order_number_sequence SET last_number=:n WHERE id=1", n=n)
        number = f"{n}-ОД"
    details = order.model_dump(mode="json", by_alias=True)
    details.update(
        bossControl=order.education_control_department_head,
        bossMethod=order.educational_methodical_center_head,
        checkSummaryDate=details["inspectionSummaryDeadline"],
        surveySummaryDate=details["surveySummaryDeadline"],
        paperReportsRequired=str(order.requires_paper_reports).lower(),
    )
    obj = SimpleNamespace(
        title=TITLE,
        details=details,
        year=academic_year(s["semester_year"], s["semester_part"]),
        semester="Весна" if s["semester_part"] == 1 else "Осень",
        date=details["orderDate"],
        number=number or "________",
    )
    blob = await run_in_threadpool(order_pdf, obj)
    key = f"orders/{uuid4().hex}.pdf"
    await put(key, blob, PDF, prior["file_key"] if prior else None)
    if prior:
        oid = prior["id"]
        await execute(
            db,
            "UPDATE orders SET status='issued',number=:n,file_key=:k,file_size=:size WHERE id=:id",
            id=oid,
            n=number,
            k=key,
            size=len(blob),
        )
    else:
        params = dict(
            **order.model_dump(),
            file_key=key,
            name=TITLE,
            number=number,
            file_size=len(blob),
            created_by_user_id=actor.id,
            creation_token=uuid4().hex,
        )
        oid = (
            await execute(
                db,
                f"INSERT INTO orders ({','.join(params)},created_at) VALUES ({','.join(':' + k for k in params)},UTC_TIMESTAMP(6))",
                **params,
            )
        ).lastrowid
    await audit(db, actor, "order." + order.status, "order", oid, following=number)
    return dto(await one(db, SELECT + " WHERE o.id=:id", id=oid))


@router.post("/orders")
async def create(data: Order, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    async with upload_transaction(db) as put:
        await lock_plan(db)
        return await issue(db, actor, data, put)


@router.post("/orders/sign/{oid}")
async def sign(oid: int, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    async with upload_transaction(db) as put:
        await lock_plan(db)
        r = await one(db, SELECT + " WHERE o.id=:id FOR UPDATE OF o", id=oid)
        data = dto(r)
        if r["status"] == "issued":
            return data
        data["status"] = "issued"
        return await issue(db, actor, Order.model_validate(data), put, r)


@router.get("/orders")
async def orders(db: Session, actor: Actor, status: str | None = None):
    require_role(actor, MANAGER_ROLES)
    return [
        dto(r)
        for r in await rows(
            db, SELECT + " WHERE :s IS NULL OR o.status=:s ORDER BY o.id DESC", s=status
        )
    ]


@router.get("/orders/{oid}")
async def details(oid: int, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    return dto(await one(db, SELECT + " WHERE o.id=:id", id=oid))


@router.get("/orders/download/{oid}")
async def download(oid: int, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    r = await one(db, "SELECT file_key FROM orders WHERE id=:id", id=oid)
    return await stored(r["file_key"], f"Приказ-{oid}.pdf")


@router.get("/teacher/deadlines")
async def deadlines(db: Session, actor: Actor):
    require_role(actor, {"teacher"})
    r = await rows(
        db, SELECT + " WHERE o.status='issued' ORDER BY o.order_date DESC,o.id DESC LIMIT 1"
    )
    if r:
        data = dto(r[0])
        return {**data, "orderId": data["id"], "orderNumber": data["number"]}
