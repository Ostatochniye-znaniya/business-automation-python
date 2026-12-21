from datetime import date

from pydantic import ValidationError as SchemaValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.modules.orders.models import Order
from app.modules.orders.schemas import OrderCalendar, OrderCreate, OrderPublication
from app.modules.periods.models import Semester

# MySQL DATE is NOT NULL for several fields even in incomplete drafts.
EMPTY_DATE = date(1000, 1, 1)


async def order_calendar(db: AsyncSession, period_id: int) -> OrderCalendar:
    order = await db.scalar(
        select(Order)
        .where(Order.semester_id == period_id, Order.status == "issued")
        .order_by(Order.id.desc())
        .limit(1)
    )
    if order is None:
        if await db.get(Semester, period_id) is None:
            raise NotFoundError("Семестр не найден")
        return OrderCalendar(period_id=period_id, status="Сроки не утверждены")

    def day(value: date | None) -> date | None:
        return None if value == EMPTY_DATE else value

    return OrderCalendar(
        period_id=period_id,
        order_id=order.id,
        status="Сроки утверждены",
        preparation_start_date=day(order.preparation_start_date),
        preparation_end_date=day(order.preparation_end_date),
        testing_start_date=day(order.testing_stage_start_date),
        testing_end_date=day(order.testing_stage_end_date),
        electronic_report_deadline=day(order.electronic_report_deadline),
        paper_reports_required=order.requires_paper_reports,
        paper_report_deadline=day(order.paper_report_deadline),
        analysis_end_date=day(order.inspection_summary_deadline),
    )


def validate_publication(data: OrderCreate, period) -> None:
    if not data.date or not data.number or not data.number.strip() or period is None:
        raise ValidationError("Для публикации укажите дату, номер приказа и проверяемый период")
    if data.year != period["academic_year"] or data.semester != (
        "Осень" if period["semester"] == 1 else "Весна"
    ):
        raise ValidationError("Учебный год и семестр должны соответствовать выбранному периоду")
    try:
        fields = OrderPublication.model_validate(data.details)
    except SchemaValidationError as error:
        names = ", ".join(str(item["loc"][0]) for item in error.errors())
        raise ValidationError(f"Заполните корректно обязательные поля приказа: {names}") from error
    if fields.eventsStartDate > fields.eventsEndDate:
        raise ValidationError("Проверьте общий период мероприятий")
    for key, value in fields.model_dump().items():
        if key in {"eventsStartDate", "eventsEndDate", "bossControl", "bossMethod"}:
            continue
        if key == "paperReportDeadline" and not period["paper_reports_required"]:
            continue
        if value is not None and not fields.eventsStartDate <= value <= fields.eventsEndDate:
            raise ValidationError(
                "Все этапы, семинар и сроки отчётов должны входить в общий период мероприятий"
            )
    if period["paper_reports_required"] and fields.paperReportDeadline is None:
        raise ValidationError("Укажите срок сдачи бумажных отчётов")
    if not (
        data.date
        <= fields.preparationStartDate
        <= fields.preparationEndDate
        <= fields.testingStartDate
        <= fields.testingEndDate
        <= fields.resultsProcessingStartDate
        <= fields.checkSummaryDate
    ):
        raise ValidationError(
            "Проверьте последовательность подготовки, тестирования и обработки результатов"
        )
    if not fields.surveyStartDate <= fields.surveyEndDate <= fields.surveySummaryDate:
        raise ValidationError("Проверьте даты анкетирования и сводного отчёта по нему")
