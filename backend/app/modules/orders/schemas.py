from datetime import date as Date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class OrderCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=255)
    number: str | None = Field(default=None, max_length=50)
    year: str = Field(pattern=r"^\d{4}(/\d{4})?$")
    semester: Literal["Весна", "Осень"]
    date: Date | None = None
    draft: bool = False
    status: Literal["draft", "project", "issued"] | None = None
    period_id: int | None = Field(default=None, gt=0)
    paper_reports_required: bool | None = None
    details: dict[str, str] = Field(default_factory=dict, max_length=30)

    @model_validator(mode="after")
    def infer_draft(self):
        self.number = self.number or None
        if self.status is None:
            self.status = "draft" if self.draft else "issued" if self.number and self.date else "draft"
        self.draft = self.status == "draft"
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
