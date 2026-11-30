from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import DepartmentType, KnowledgeTestStatus
from app.modules.dashboard.schemas import DashboardRead, DepartmentSummary, PeriodSummary
from app.modules.disciplines.schemas import DashboardStatistics as DisciplineStatistics
from app.modules.groups.schemas import DashboardStatistics as GroupStatistics
from app.modules.reports.schemas import ReportStatistics


class DashboardService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_dashboard(self, period_id: int) -> DashboardRead:
        from app.modules.departments.models import Department
        from app.modules.groups.models import StudyGroup
        from app.modules.groups.recommendation_models import GroupRecommendation
        from app.modules.periods.models import TestingPeriod
        from app.modules.reports.models import Report
        from app.modules.testing.models import GroupParticipation, KnowledgeTest

        period = await self.session.get(TestingPeriod, period_id)
        if period is None:
            from app.core.exceptions import NotFoundError

            raise NotFoundError("TestingPeriod not found")

        # --- 1. Получаем все факультеты/институты ---
        departments = (
            await self.session.scalars(
                select(Department)
                .where(Department.type.in_([DepartmentType.FACULTY, DepartmentType.INSTITUTE]))
                .order_by(Department.id)
            )
        ).all()

        if not departments:
            return DashboardRead(
                period=PeriodSummary(id=period.id, name=period.name),
                departments=[],
            )

        # --- 2. Строим маппинг faculty_id → все ID поддерева (одним запросом) ---
        pairs = (await self.session.execute(select(Department.id, Department.parent_id))).all()

        children_map: dict[int, set[int]] = {}
        for dept_id, parent_id in pairs:
            if parent_id is not None:
                children_map.setdefault(parent_id, set()).add(dept_id)

        faculty_subtree: dict[int, set[int]] = {}
        for dept in departments:
            subtree = {dept.id}
            queue = [dept.id]
            while queue:
                node = queue.pop()
                for child in children_map.get(node, set()):
                    if child not in subtree:
                        subtree.add(child)
                        queue.append(child)
            faculty_subtree[dept.id] = subtree

        # Все ID поддеревьев (для фильтрации запросов)
        all_ids: set[int] = set()
        for ids in faculty_subtree.values():
            all_ids.update(ids)

        # --- 3. Агрегатный запрос: GroupRecommendation (рекомендованные группы) ---
        rec_rows = (
            await self.session.execute(
                select(
                    StudyGroup.department_id,
                    func.count(GroupRecommendation.id).label("cnt"),
                )
                .join(GroupRecommendation, GroupRecommendation.group_id == StudyGroup.id)
                .where(
                    GroupRecommendation.period_id == period_id,
                    GroupRecommendation.recommended.is_(True),
                    StudyGroup.department_id.in_(all_ids),
                )
                .group_by(StudyGroup.department_id)
            )
        ).all()
        rec_by_dept: dict[int, int] = {row.department_id: row.cnt for row in rec_rows}

        # --- 4. Агрегатный запрос: GroupParticipation (участвующие группы) ---
        part_rows = (
            await self.session.execute(
                select(
                    StudyGroup.department_id,
                    func.count(GroupParticipation.id).label("cnt"),
                )
                .join(GroupParticipation, GroupParticipation.group_id == StudyGroup.id)
                .where(
                    GroupParticipation.period_id == period_id,
                    GroupParticipation.participates.is_(True),
                    StudyGroup.department_id.in_(all_ids),
                )
                .group_by(StudyGroup.department_id)
            )
        ).all()
        part_by_dept: dict[int, int] = {row.department_id: row.cnt for row in part_rows}

        # --- 5. Агрегатный запрос: KnowledgeTest (запланированные, не отменённые) ---
        kt_rows = (
            await self.session.execute(
                select(
                    StudyGroup.department_id,
                    func.count(KnowledgeTest.id).label("cnt"),
                )
                .join(KnowledgeTest, KnowledgeTest.group_id == StudyGroup.id)
                .where(
                    KnowledgeTest.period_id == period_id,
                    KnowledgeTest.status != KnowledgeTestStatus.CANCELLED,
                    StudyGroup.department_id.in_(all_ids),
                )
                .group_by(StudyGroup.department_id)
            )
        ).all()
        kt_by_dept: dict[int, int] = {row.department_id: row.cnt for row in kt_rows}

        # --- 6. Агрегатный запрос: Report (статусы электронных/бумажных отчётов) ---
        report_rows = (
            await self.session.execute(
                select(
                    StudyGroup.department_id,
                    func.sum(case((Report.electronic_status == "APPROVED", 1), else_=0)),
                    func.sum(case((Report.electronic_status == "REJECTED", 1), else_=0)),
                    func.sum(case((Report.paper_status == "APPROVED", 1), else_=0)),
                    func.sum(case((Report.paper_status == "REJECTED", 1), else_=0)),
                )
                .join(KnowledgeTest, KnowledgeTest.id == Report.knowledge_test_id)
                .join(StudyGroup, StudyGroup.id == KnowledgeTest.group_id)
                .where(
                    KnowledgeTest.period_id == period_id,
                    StudyGroup.department_id.in_(all_ids),
                )
                .group_by(StudyGroup.department_id)
            )
        ).all()

        report_stats_by_dept = {
            dept_id: {
                "electronic_submitted": electronic_submitted,
                "electronic_with_issues": electronic_with_issues,
                "paper_submitted": paper_submitted,
                "paper_with_issues": paper_with_issues,
            }
            for dept_id, electronic_submitted, electronic_with_issues, paper_submitted, paper_with_issues in report_rows
        }

        # --- 7. Собираем результат в памяти ---
        rows: list[DepartmentSummary] = []
        for dept in departments:
            subtree = faculty_subtree[dept.id]

            req_groups = sum(rec_by_dept.get(did, 0) for did in subtree)
            act_groups = sum(part_by_dept.get(did, 0) for did in subtree)

            req_disciplines = 2 * act_groups
            act_disciplines = sum(kt_by_dept.get(did, 0) for did in subtree)

            rep_stats_raw: dict[str, int] = {
                "electronic_submitted": 0,
                "electronic_with_issues": 0,
                "paper_submitted": 0,
                "paper_with_issues": 0,
            }
            for did in subtree:
                if did in report_stats_by_dept:
                    for key in rep_stats_raw:
                        rep_stats_raw[key] += report_stats_by_dept[did][key]

            rows.append(
                DepartmentSummary(
                    id=dept.id,
                    name=dept.name,
                    groups=GroupStatistics(required=req_groups, actual=act_groups),
                    disciplines=DisciplineStatistics(
                        required=req_disciplines, actual=act_disciplines
                    ),
                    reports=ReportStatistics(**rep_stats_raw),
                    all_submitted=bool(
                        req_disciplines
                        and act_disciplines == req_disciplines
                        and rep_stats_raw["electronic_submitted"] == req_disciplines
                        and (
                            not period.paper_reports_required
                            or rep_stats_raw["paper_submitted"] == req_disciplines
                        )
                    ),
                )
            )

        return DashboardRead(
            period=PeriodSummary(id=period.id, name=period.name),
            departments=rows,
        )
