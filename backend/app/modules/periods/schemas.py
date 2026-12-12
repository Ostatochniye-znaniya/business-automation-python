from typing import Literal

from pydantic import BaseModel

ClosureReason = Literal["RESULTS_INCOMPLETE", "ELECTRONIC_NOT_APPROVED", "PAPER_NOT_APPROVED"]


class PeriodClosureCheck(BaseModel):
    knowledge_test_id: int
    group_name: str
    discipline_name: str
    reasons: list[ClosureReason]


class ClosureSummary(BaseModel):
    period_id: int
    paper_reports_required: bool
    total_checks: int
    complete_checks: int
    results_pending: int
    electronic_pending: int
    paper_pending: int
    pending_checks: list[PeriodClosureCheck]
