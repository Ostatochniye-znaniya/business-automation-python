from pydantic import ValidationError as SchemaValidationError

from app.core.exceptions import ValidationError
from app.modules.orders.schemas import OrderCreate, OrderPublication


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
