from datetime import date as Date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class OrderCalendar(BaseModel):
    period_id: int
    order_id: int | None = None
    status: Literal["Сроки утверждены", "Сроки не утверждены"]
    preparation_start_date: Date | None = None
    preparation_end_date: Date | None = None
    testing_start_date: Date | None = None
    testing_end_date: Date | None = None
    electronic_report_deadline: Date | None = None
    paper_reports_required: bool | None = None
    paper_report_deadline: Date | None = None
    analysis_end_date: Date | None = None


class OrderCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=255)
    number: str | None = Field(default=None, max_length=50)
    year: str = Field(pattern=r"^\d{4}(/\d{4})?$")
    semester: Literal["Весна", "Осень"]
    date: Date | None = None
    draft: bool = False
    period_id: int | None = Field(default=None, gt=0)
    details: dict[str, str] = Field(default_factory=dict, max_length=30)

    @model_validator(mode="after")
    def infer_draft(self):
        self.number = self.number or None
        self.draft = self.draft or not self.number or not self.date
        self.details = {k: v for k, v in self.details.items() if v and not k.startswith("__")}
        for key, value in self.details.items():
            if key in {"bossMethod", "bossControl"} and len(value) > 200:
                raise ValueError("ФИО не должно превышать 200 символов")
            if key.endswith("Date") or key.endswith("Deadline"):
                try:
                    self.details[key] = Date.fromisoformat(value).isoformat()
                except ValueError as exc:
                    raise ValueError("Укажите корректные даты мероприятий и отчётов") from exc
        return self


class OrderPublication(BaseModel):
    """Fields required for the printable order, matching the C# develop contract."""

    model_config = ConfigDict(str_strip_whitespace=True)
    bossControl: str = Field(min_length=1, max_length=200)
    bossMethod: str = Field(min_length=1, max_length=200)
    checkSummaryDate: Date
    surveySummaryDate: Date
    electronicReportDeadline: Date
    paperReportDeadline: Date | None = None
    testingStartDate: Date
    testingEndDate: Date
    surveyStartDate: Date
    surveyEndDate: Date
    preparationStartDate: Date
    preparationEndDate: Date
    resultsProcessingStartDate: Date
    seminarDate: Date
    eventsStartDate: Date
    eventsEndDate: Date
