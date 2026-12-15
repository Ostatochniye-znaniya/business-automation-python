from datetime import date as Date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class OrderCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    number: str | None = Field(default=None, max_length=50)
    year: str = Field(pattern=r"^\d{4}(/\d{4})?$")
    semester: Literal["Весна", "Осень"]
    date: Date | None = None
    draft: bool = True
    period_id: int | None = Field(default=None, gt=0)
    details: dict[str, str] = Field(default_factory=dict, max_length=30)

    @model_validator(mode="after")
    def infer_draft(self):
        self.draft = not (self.number and self.number.strip() and self.date)
        if "eventsStartDate" in self.details:
            self.details["surveyStartDate"] = self.details["eventsStartDate"]
        if "eventsEndDate" in self.details:
            self.details["surveyEndDate"] = self.details["eventsEndDate"]
        if "checkSummaryDate" in self.details:
            self.details["surveySummaryDate"] = self.details["checkSummaryDate"]
        return self


class OrderRead(OrderCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int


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
