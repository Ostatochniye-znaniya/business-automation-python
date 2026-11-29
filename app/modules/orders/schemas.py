from datetime import date as Date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class OrderCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    number: str | None = Field(default=None, max_length=50)
    year: str = Field(default="", max_length=9)
    semester: Literal["Весна", "Осень"]
    date: Date | None = None
    draft: bool = True
    period_id: int | None = Field(default=None, gt=0)
    details: dict[str, str] = Field(default_factory=dict, max_length=30)


class OrderRead(OrderCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int


class OrderPublication(BaseModel):
    """Fields required for the printable order."""

    model_config = ConfigDict(str_strip_whitespace=True)
    bossControl: str = Field(min_length=1, max_length=200)
    bossMethod: str = Field(min_length=1, max_length=200)
    checkSummaryDate: Date
    electronicReportDeadline: Date
    paperReportDeadline: Date | None = None
    testingStartDate: Date
    testingEndDate: Date
    preparationStartDate: Date
    preparationEndDate: Date
    resultsProcessingStartDate: Date
