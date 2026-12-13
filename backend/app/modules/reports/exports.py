from datetime import UTC

from sqlalchemy import select

from app.core.enums import DepartmentType, KnowledgeTestStatus, UserRole
from app.core.exceptions import ForbiddenError, ValidationError
from app.core.time import MOSCOW
from app.modules.departments.models import Department
from app.modules.periods.service import PeriodService
from app.modules.results.models import TestResult
from app.modules.students.service import StudentService
from app.modules.testing.service import TestingService
from app.modules.testing.workflow import TestingWorkflow
from app.modules.users.models import User
from app.modules.users.service import UserService


class ExportService:
    """Export use cases. All bulk queries use eager loading to avoid N+1."""

    def __init__(self, session):
        self.session = session

    # ------------------------------------------------------------------
    #  Internal helpers — batch-loaded supplementary data
    # ------------------------------------------------------------------

    async def _load_all_departments(self) -> dict[int, Department]:
        """Load every department once so the faculty walk is pure in-memory."""
        rows = (await self.session.scalars(select(Department))).all()
        return {d.id: d for d in rows}

    async def _load_heads_by_department(
        self, department_ids: set[int]
    ) -> dict[int, dict[str, str]]:
        if not department_ids:
            return {}
        users = (
            await self.session.scalars(
                select(User).where(
                    User.department_id.in_(department_ids),
                    User.role.in_([UserRole.CHAIR_HEAD, UserRole.DEPARTMENT_HEAD]),
                    User.is_active.is_(True),
                )
            )
        ).all()
        result: dict[int, dict[str, str]] = {}
        for dept_id in department_ids:
            result[dept_id] = {
                "CHAIR_HEAD": "__________________",
                "DEPARTMENT_HEAD": "__________________",
            }
        for user in users:
            d = result.setdefault(
                user.department_id,
                {
                    "CHAIR_HEAD": "__________________",
                    "DEPARTMENT_HEAD": "__________________",
                },
            )
            d[user.role.value] = user.full_name
        return result

    @staticmethod
    def _resolve_faculty(test, departments: dict[int, Department]) -> Department | None:
        group = test.group
        if not group:
            return None
        program = group.program if hasattr(group, "program") else None
        start_id = group.department_id or (program.faculty_id if program else None)
        if start_id is None:
            return None
        faculty = departments.get(start_id)
        visited: set[int] = set()
        while faculty and faculty.type not in {"FACULTY", "INSTITUTE"}:
            if not faculty.parent_id or faculty.id in visited:
                return None
            visited.add(faculty.id)
            faculty = departments.get(faculty.parent_id)
        return faculty

    def _build_context(
        self, test, departments: dict[int, Department], heads: dict[int, dict[str, str]]
    ) -> dict:
        group = test.group
        discipline = test.discipline
        period = test.period
        program = group.program if (group and hasattr(group, "program")) else None
        teacher = test.teacher
        department = (
            discipline.department if (discipline and hasattr(discipline, "department")) else None
        )
        faculty = self._resolve_faculty(test, departments)
        faculty_id = faculty.id if faculty else None
        reports = test.reports_list or []
        report = reports[0] if reports else None
        chair_head = ""
        if discipline and discipline.department_id:
            chair_head = heads.get(discipline.department_id, {}).get(
                "CHAIR_HEAD", "__________________"
            )
        faculty_head = ""
        if faculty_id:
            faculty_head = heads.get(faculty_id, {}).get("DEPARTMENT_HEAD", "__________________")
        return {
            "group": group.name if group else "",
            "discipline": discipline.name if discipline else "",
            "academic_year": period.academic_year if period else "",
            "program": f"{program.code or ''} {program.name}".strip() if program else None,
            "program_code": program.code or "" if program else "",
            "program_name": program.name if program else "",
            "faculty": faculty.name if faculty else "",
            "teacher": ", ".join(item.teacher.full_name for item in test.assignments)
            if test.assignments
            else (teacher.full_name if teacher else ""),
            "department": department.name if department else "",
            "previous_teacher": report.previous_teacher_name if report else None,
            "chair_head": chair_head,
            "faculty_head": faculty_head,
        }

    # ------------------------------------------------------------------
    #  Summary  (period-scoped, bulk)
    # ------------------------------------------------------------------

    async def summary(self, period_id, actor):
        from app.core.permissions import MANAGERS, require_role
        from app.modules.reports.documents import csv_bytes

        require_role(actor, MANAGERS)
        await PeriodService(self.session).get_by_id(period_id)
        tests = await TestingService(self.session).list_all_by_period(period_id)
        departments = await self._load_all_departments()
        dept_ids: set[int] = set()
        for test in tests:
            if test.discipline and test.discipline.department_id:
                dept_ids.add(test.discipline.department_id)
            group = test.group
            if group:
                program = group.program if hasattr(group, "program") else None
                start_id = group.department_id or (program.faculty_id if program else None)
                cur = departments.get(start_id) if start_id else None
                while cur:
                    dept_ids.add(cur.id)
                    cur = departments.get(cur.parent_id) if cur.parent_id else None
        heads = await self._load_heads_by_department(dept_ids)
        test_ids = [t.id for t in tests]
        results_by_test: dict[int, list[TestResult]] = {}
        if test_ids:
            for row in (
                (
                    await self.session.execute(
                        select(TestResult).where(TestResult.knowledge_test_id.in_(test_ids))
                    )
                )
                .scalars()
                .all()
            ):
                results_by_test.setdefault(row.knowledge_test_id, []).append(row)
        group_ids = {t.group_id for t in tests if t.group_id}
        students_by_group = await StudentService(self.session).count_by_groups(group_ids)
        rows = []
        for test in tests:
            if test.status == KnowledgeTestStatus.CANCELLED:
                continue
            ctx = self._build_context(test, departments, heads)
            results = results_by_test.get(test.id, [])
            reports = test.reports_list or []
            report = reports[0] if reports else None
            total_students = students_by_group.get(test.group_id, 0)
            participated = sum(1 for r in results if r.participation_status == "PASSED")
            period = test.period
            rows.append(
                [
                    ctx["group"],
                    ctx["program"],
                    ctx["discipline"],
                    ctx["teacher"],
                    test.status,
                    len(results),
                    sum(1 for r in results if r.participation_status == "PASSED"),
                    sum(1 for r in results if r.participation_status == "ABSENT"),
                    sum(1 for r in results if r.participation_status == "NOT_ADMITTED"),
                    report.electronic_status if report else "MISSING",
                    (report.paper_status if report else "MISSING")
                    if period.paper_reports_required
                    else "NOT_REQUIRED",
                    total_students,
                    round(100 * participated / total_students, 2) if total_students else 0,
                    total_students > 0 and 2 * participated >= total_students,
                ]
            )
        return csv_bytes(
            [
                "Группа",
                "Профиль",
                "Дисциплина",
                "Преподаватель",
                "Статус",
                "Записей результатов",
                "Прошли тестирование",
                "Не явились",
                "Не допущены",
                "Электронный отчёт",
                "Бумажный отчёт",
                "Всего студентов в группе",
                "Участие, %",
                "Участвовали не менее 50%",
            ],
            rows,
        )

    # ------------------------------------------------------------------
    #  Single-test report  (test-scoped, for PDF / DOCX generation)
    # ------------------------------------------------------------------

    async def summary_pdf(self, period_id, actor) -> bytes:
        from datetime import date

        from starlette.concurrency import run_in_threadpool

        from app.core.exceptions import ValidationError
        from app.core.permissions import MANAGERS, require_role
        from app.modules.orders.models import Order
        from app.modules.reports.analysis_data import (
            Analysis,
            ReportCheck,
            ReportOrder,
            ReportPeriod,
            StudentOutcome,
        )
        from app.modules.reports.analytical_pdf import analytical_pdf

        require_role(actor, MANAGERS)
        period = await PeriodService(self.session).get_by_id(period_id)
        tests = [
            test
            for test in await TestingService(self.session).list_all_by_period(period_id)
            if test.status == KnowledgeTestStatus.COMPLETED
        ]
        if not tests:
            raise ValidationError("В выбранном семестре нет завершённых ведомостей")
        departments = await self._load_all_departments()
        outcomes = {test.id: [] for test in tests}
        results = await self.session.scalars(
            select(TestResult).where(TestResult.knowledge_test_id.in_(outcomes))
        )
        for result in results:
            outcomes[result.knowledge_test_id].append(
                StudentOutcome(
                    result.student_id,
                    result.participation_status,
                    result.intermediate_result,
                    result.testing_result,
                )
            )

        analysis = Analysis()
        for test in tests:
            faculty = self._resolve_faculty(test, departments)
            program = test.group.program
            analysis.add(
                ReportCheck(
                    group_id=test.group_id,
                    discipline_id=test.discipline_id,
                    faculty_id=faculty.id if faculty else None,
                    faculty_name=faculty.name if faculty else None,
                    program_id=program.id if program else None,
                    program_name=" ".join(filter(None, (program.code, program.name)))
                    if program
                    else "",
                    kind=test.assessment_type,
                ),
                outcomes[test.id],
            )
        issued = await self.session.scalar(
            select(Order)
            .where(Order.period_id == period_id, Order.draft.is_(False))
            .order_by(Order.date.desc(), Order.id.desc())
            .limit(1)
        )
        order = None
        if issued:
            start = issued.details.get("testingStartDate")
            end = issued.details.get("testingEndDate")
            order = ReportOrder(
                issued.number,
                date.fromisoformat(issued.date),
                date.fromisoformat(start) if start else None,
                date.fromisoformat(end) if end else None,
            )
        dates = ReportPeriod(
            period.name, period.academic_year, period.semester, period.start_date, period.end_date
        )
        return await run_in_threadpool(analytical_pdf, dates, order, analysis)

    async def report(self, test_id, actor, *, template=False, pdf=False):
        # Permission check (may raise ForbiddenError)
        test = await TestingWorkflow(self.session).get_test(test_id, actor)
        if not template and test.status != KnowledgeTestStatus.COMPLETED:
            raise ValidationError("Печатный отчёт доступен после заполнения результатов")

        # Reload with eager-loaded relationships
        test = await TestingService(self.session).get_by_id_with_relations(test_id)
        departments = await self._load_all_departments()

        dept_ids: set[int] = set()
        if test.discipline and test.discipline.department_id:
            dept_ids.add(test.discipline.department_id)
        group = test.group
        if group:
            program = group.program if hasattr(group, "program") else None
            start_id = group.department_id or (program.faculty_id if program else None)
            cur = departments.get(start_id) if start_id else None
            while cur:
                dept_ids.add(cur.id)
                cur = departments.get(cur.parent_id) if cur.parent_id else None
        heads = await self._load_heads_by_department(dept_ids)

        ctx = self._build_context(test, departments, heads)

        # Load results
        results = (
            await self.session.scalars(
                select(TestResult)
                .where(TestResult.knowledge_test_id == test_id)
                .order_by(TestResult.id)
            )
        ).all()

        from app.modules.students.models import Student

        names = dict(
            (
                await self.session.execute(
                    select(Student.id, Student.full_name)
                    .join(TestResult, TestResult.student_id == Student.id)
                    .where(TestResult.knowledge_test_id == test_id)
                )
            ).all()
        )
        rows = []
        for result in results:
            rows.append(
                {
                    "student": names.get(result.student_id, ""),
                    "intermediate_result": result.intermediate_result,
                    "testing_result": result.testing_result,
                    "participation_status": result.participation_status,
                }
            )
        rows.sort(key=lambda row: row["student"])

        if template:
            students = (
                await self.session.scalars(
                    select(Student)
                    .where(Student.group_id == test.group_id)
                    .order_by(Student.full_name)
                )
            ).all()
            rows = [{"student": s.full_name} for s in students]

        from starlette.concurrency import run_in_threadpool

        from app.modules.reports.documents import report_docx, report_pdf

        return await run_in_threadpool(report_pdf if pdf else report_docx, ctx, rows, template)

    # ------------------------------------------------------------------
    #  Schedule  (period-scoped, bulk)
    # ------------------------------------------------------------------

    async def schedule(self, period_id, actor, department_id=None, signatory=""):
        from app.core.permissions import PLANNERS, require_role

        require_role(actor, PLANNERS | {UserRole.DEPARTMENT_HEAD, UserRole.TEACHER})
        period = await PeriodService(self.session).get_by_id(period_id)

        # 1) Load all tests with relationships in one query
        tests = await TestingService(self.session).list_all_by_period(period_id)

        # 2) Batch-load supplementary data
        departments = await self._load_all_departments()

        dept_ids: set[int] = set()
        for test in tests:
            if test.discipline and test.discipline.department_id:
                dept_ids.add(test.discipline.department_id)
            group = test.group
            if group:
                program = group.program if hasattr(group, "program") else None
                start_id = group.department_id or (program.faculty_id if program else None)
                cur = departments.get(start_id) if start_id else None
                while cur:
                    dept_ids.add(cur.id)
                    cur = departments.get(cur.parent_id) if cur.parent_id else None
        heads = await self._load_heads_by_department(dept_ids)

        # Pre-compute department subtree if filtering by department
        subtree: set[int] | None = None
        if department_id:
            from app.modules.departments.service import DepartmentService

            faculty = await DepartmentService(self.session).get_by_id(department_id)
            if faculty.type not in {DepartmentType.FACULTY, DepartmentType.INSTITUTE}:
                raise ValidationError("Для формирования графика выберите факультет или институт")
            head = await UserService(self.session).get_head(faculty.id, UserRole.DEPARTMENT_HEAD)
            if head is None or not head.full_name.strip():
                raise ValidationError(
                    f"Для подразделения «{faculty.name}» не задан подписант графика"
                )
            default_position = (
                "Декан" if faculty.type == DepartmentType.FACULTY else "Директор института"
            )
            position = (head.position or "").strip() or default_position
            signatory = f"{position} __________________ / {head.full_name.strip()}"
            subtree = await DepartmentService(self.session).subtree_ids(faculty.id)

        rows = []
        for test in tests:
            if test.status == KnowledgeTestStatus.CANCELLED or test.agreement_status != "AGREED":
                continue
            try:
                await TestingWorkflow(self.session).get_test(test.id, actor)
            except ForbiddenError:
                continue
            # Department filter (pure in-memory thanks to eager loading)
            if subtree is not None:
                if not test.group:
                    continue
                group_department_id = test.group.department_id
                if group_department_id is None and test.group.program:
                    group_department_id = test.group.program.faculty_id
                if group_department_id not in subtree:
                    continue

            ctx = self._build_context(test, departments, heads)
            for entry in test.assignments or [test]:
                rows.append(
                    [
                        str(len(rows) + 1),
                        ctx["group"],
                        str(ctx["program"] or ""),
                        ctx["discipline"],
                        ctx["department"],
                        entry.teacher.full_name if entry.teacher else "",
                        entry.scheduled_at.replace(tzinfo=UTC)
                        .astimezone(MOSCOW)
                        .strftime("%d.%m.%Y %H:%M")
                        if entry.scheduled_at
                        else "",
                        test.room or "",
                    ]
                )

        rows.sort(key=lambda row: (row[1], row[6]))
        for index, row in enumerate(rows, 1):
            row[0] = str(index)

        from starlette.concurrency import run_in_threadpool

        from app.modules.reports.documents import schedule_pdf

        return await run_in_threadpool(
            schedule_pdf,
            f"График проверки остаточных знаний. {period.name}",
            rows,
            signatory or "Декан / Директор __________________ / __________________",
        )
