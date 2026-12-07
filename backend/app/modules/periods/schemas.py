from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.enums import TestingPeriodStatus


class TestingPeriodBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    academic_year: str = Field(min_length=1, max_length=9)
    semester: int = Field(ge=1, le=2)
    start_date: date
    end_date: date
    status: TestingPeriodStatus = TestingPeriodStatus.DRAFT
    paper_reports_required: bool = False


class ReportPolicyUpdate(BaseModel):
    paper_reports_required: bool


class TestingPeriodCreate(TestingPeriodBase):
    @model_validator(mode="after")
    def validate_dates(self) -> "TestingPeriodCreate":
        if self.end_date < self.start_date:
            raise ValueError("end_date must not precede start_date")
        return self


class TestingPeriodRead(TestingPeriodBase):
    model_config = ConfigDict(from_attributes=True)
    id: int


ClosureReason = Literal["RESULTS_INCOMPLETE", "ELECTRONIC_NOT_APPROVED", "PAPER_NOT_APPROVED"]


class PeriodClosureCheck(BaseModel):
    knowledge_test_id: int
    group_name: str
    discipline_name: str
    reasons: list[ClosureReason]


class PeriodClosureSummary(BaseModel):
    period_id: int
    period_name: str
    period_status: TestingPeriodStatus
    paper_reports_required: bool
    total_checks: int
    complete_checks: int
    results_pending: int
    electronic_pending: int
    paper_pending: int
    pending_checks: list[PeriodClosureCheck]
