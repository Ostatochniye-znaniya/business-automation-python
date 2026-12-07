"""Readiness for closing a semester, including checks without reports."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import KnowledgeTestStatus
from app.core.permissions import MANAGERS, require_role
from app.modules.disciplines.models import Discipline
from app.modules.groups.models import StudyGroup
from app.modules.periods.schemas import PeriodClosureCheck, PeriodClosureSummary
from app.modules.periods.service import PeriodService
from app.modules.reports.models import Report
from app.modules.testing.models import KnowledgeTest
from app.modules.users.schemas import UserRead


class PeriodClosureService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def summary(self, period_id: int, actor: UserRead) -> PeriodClosureSummary:
        require_role(actor, MANAGERS)
        period = await PeriodService(self.session).get_by_id(period_id)
        records = await self.session.execute(
            select(
                KnowledgeTest.id,
                KnowledgeTest.status,
                StudyGroup.name,
                Discipline.name,
                Report.electronic_status,
                Report.paper_status,
            )
            .join(StudyGroup, StudyGroup.id == KnowledgeTest.group_id)
            .join(Discipline, Discipline.id == KnowledgeTest.discipline_id)
            .outerjoin(Report, Report.knowledge_test_id == KnowledgeTest.id)
            .where(
                KnowledgeTest.period_id == period_id,
                KnowledgeTest.status != KnowledgeTestStatus.CANCELLED,
            )
            .order_by(StudyGroup.name, Discipline.name, KnowledgeTest.id)
        )
        summary = PeriodClosureSummary(
            period_id=period.id,
            period_name=period.name,
            period_status=period.status,
            paper_reports_required=period.paper_reports_required,
            total_checks=0,
            complete_checks=0,
            results_pending=0,
            electronic_pending=0,
            paper_pending=0,
            pending_checks=[],
        )
        for test_id, status, group, discipline, electronic, paper in records:
            summary.total_checks += 1
            reasons = []
            if status != KnowledgeTestStatus.COMPLETED:
                summary.results_pending += 1
                reasons.append("RESULTS_INCOMPLETE")
            if electronic != "APPROVED":
                summary.electronic_pending += 1
                reasons.append("ELECTRONIC_NOT_APPROVED")
            if period.paper_reports_required and paper != "APPROVED":
                summary.paper_pending += 1
                reasons.append("PAPER_NOT_APPROVED")
            if reasons:
                summary.pending_checks.append(
                    PeriodClosureCheck(
                        knowledge_test_id=test_id,
                        group_name=group,
                        discipline_name=discipline,
                        reasons=reasons,
                    )
                )
            else:
                summary.complete_checks += 1
        return summary
