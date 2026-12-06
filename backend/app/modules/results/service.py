from typing import Any

from pydantic import ValidationError as SchemaValidationError
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import KnowledgeTestStatus, ParticipationStatus, UserRole
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.permissions import MANAGERS, audit, require_role
from app.modules.reports.models import Report
from app.modules.results.models import TestResult
from app.modules.results.schemas import (
    ResultSheetSave,
    StatementRowError,
    TestResultCreate,
    TestResultRow,
)
from app.modules.students.models import Student
from app.modules.testing.models import KnowledgeTest
from app.modules.testing.workflow import TestingWorkflow
from app.modules.users.schemas import UserRead

# MySQL stores both grades as single-precision FLOAT.
MAX_GRADE_MAGNITUDE = 3.4028234663852886e38


class InvalidStatementError(ValidationError):
    def __init__(self, errors: list[StatementRowError]):
        super().__init__("Исправьте ошибки в ведомости")
        self.errors = errors


class ResultService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def participation_counts(self, test_ids: set[int]) -> dict[int, int]:
        from sqlalchemy import func

        return dict(
            (
                await self.session.execute(
                    select(TestResult.knowledge_test_id, func.count(TestResult.id))
                    .where(
                        TestResult.knowledge_test_id.in_(test_ids),
                        TestResult.participation_status == ParticipationStatus.PASSED,
                    )
                    .group_by(TestResult.knowledge_test_id)
                )
            ).all()
        )

    async def has_student_results(self, student_id: int) -> bool:
        return bool(
            await self.session.scalar(
                select(TestResult.id).where(TestResult.student_id == student_id).limit(1)
            )
        )

    async def get_by_id(self, entity_id: int) -> TestResult:
        entity = await self.session.get(TestResult, entity_id)
        if entity is None:
            raise NotFoundError("TestResult not found")
        return entity

    async def get_by_test(
        self, knowledge_test_id: int, offset: int = 0, limit: int = 100
    ) -> list[TestResult]:
        return list(
            (
                await self.session.scalars(
                    select(TestResult)
                    .where(TestResult.knowledge_test_id == knowledge_test_id)
                    .offset(offset)
                    .limit(limit)
                )
            ).all()
        )

    async def save_result(self, data: TestResultCreate, actor: UserRead) -> TestResult:
        test = await self.get_editable_test(data.knowledge_test_id, actor)
        student = await self.session.get(Student, data.student_id)
        if student is None or student.group_id != test.group_id:
            raise ValidationError("Студент не относится к группе проверки")
        if message := data.testing_result_error():
            raise ValidationError(message)
        await self.require_editable_report(test.id)
        entity = await self.session.scalar(
            select(TestResult).where(
                TestResult.knowledge_test_id == test.id, TestResult.student_id == student.id
            )
        )
        if entity is None:
            entity = TestResult()
            self.session.add(entity)
        for key, value in data.model_dump().items():
            setattr(entity, key, value)
        test.status = KnowledgeTestStatus.IN_PROGRESS
        audit(self.session, actor, "result.save", test.id)
        await self.session.commit()
        await self.session.refresh(entity)
        return entity

    async def get_editable_test(self, test_id: int, actor: UserRead) -> KnowledgeTest:
        require_role(actor, MANAGERS | {UserRole.TEACHER})
        test = await TestingWorkflow(self.session).get_test(test_id, actor, write=True)
        if test.status == KnowledgeTestStatus.CANCELLED or test.agreement_status != "AGREED":
            raise ConflictError("Проверка должна быть согласована с преподавателем")
        return test

    async def require_editable_report(self, test_id: int) -> None:
        report_id = await self.session.scalar(
            select(Report.id)
            .where(
                Report.knowledge_test_id == test_id,
                Report.electronic_status.in_(("SUBMITTED", "APPROVED")),
            )
            .with_for_update()
        )
        if report_id is not None:
            raise ConflictError("Отзовите отчёт с проверки перед изменением результатов")

    async def save_statement(
        self, test_id: int, rows: list[dict[str, Any]], actor: UserRead
    ) -> list[TestResult]:
        test = await self.get_editable_test(test_id, actor)
        await self.require_editable_report(test.id)
        roster_query = select(Student.id).where(Student.group_id == test.group_id).with_for_update()
        roster = set(await self.session.scalars(roster_query))
        rows = self.validate_statement(rows, roster)
        if not rows:
            raise ConflictError("В группе нет студентов для заполнения ведомости")
        existing = {
            result.student_id: result
            for result in await self.session.scalars(
                select(TestResult).where(TestResult.knowledge_test_id == test.id).with_for_update()
            )
        }
        saved = []
        for row in rows:
            result = existing.get(row.student_id)
            if result is None:
                result = TestResult(knowledge_test_id=test.id)
                self.session.add(result)
            for field, value in row.model_dump().items():
                setattr(result, field, value)
            saved.append(result)
        test.status = KnowledgeTestStatus.IN_PROGRESS
        audit(self.session, actor, "result.save_statement", test.id)
        await self.session.commit()
        return saved

    @staticmethod
    def validate_statement(raw_rows: list[dict[str, Any]], roster: set[int]) -> list[TestResultRow]:
        seen: set[int] = set()
        errors: list[StatementRowError] = []
        rows: list[TestResultRow] = []
        for index, raw_row in enumerate(raw_rows):
            raw_id = raw_row.get("student_id")
            student_id = raw_id if type(raw_id) is int and raw_id > 0 else None
            try:
                row = TestResultRow.model_validate(raw_row)
            except SchemaValidationError as exc:
                errors.extend(
                    StatementRowError(
                        student_id=student_id,
                        row_index=index,
                        field=str(error["loc"][0]),
                        message=error["msg"],
                    )
                    for error in exc.errors()
                )
                if student_id is not None:
                    seen.add(student_id)
                continue

            row_errors = {}
            if row.student_id not in roster:
                row_errors["student_id"] = "Студент не относится к группе проверки"
            elif row.student_id in seen:
                row_errors["student_id"] = "Студент повторяется в ведомости"
            if message := row.testing_result_error():
                row_errors["testing_result"] = message
            for field in ("intermediate_result", "testing_result"):
                value = getattr(row, field)
                if value is not None and abs(value) > MAX_GRADE_MAGNITUDE:
                    row_errors.setdefault(field, "Оценка выходит за допустимый числовой диапазон")
            errors.extend(
                StatementRowError(
                    student_id=row.student_id, row_index=index, field=field, message=message
                )
                for field, message in row_errors.items()
            )
            seen.add(row.student_id)
            rows.append(row)

        errors.extend(
            StatementRowError(
                student_id=student_id, field="student_id", message="В ведомости нет строки студента"
            )
            for student_id in sorted(roster - seen)
        )
        if errors:
            raise InvalidStatementError(errors)
        return rows

    async def save_sheet(self, data: ResultSheetSave, actor: UserRead) -> list[TestResult]:
        require_role(actor, MANAGERS | {UserRole.TEACHER})
        test = await TestingWorkflow(self.session).get_test(data.knowledge_test_id, actor, write=True)
        if test.status == KnowledgeTestStatus.CANCELLED or test.agreement_status != "AGREED":
            raise ConflictError("Проверка должна быть согласована с преподавателем")
        from app.modules.reports.service import ReportService

        reports = await ReportService(self.session).get_by_test(test.id)
        if reports and reports[0].electronic_status in {"SUBMITTED", "APPROVED"}:
            raise ConflictError("Отзовите отчёт с проверки перед изменением результатов")
        students = set((await self.session.scalars(select(Student.id).where(Student.group_id == test.group_id))).all())
        submitted = [row.student_id for row in data.rows]
        errors: dict[str, str] = {}
        for row in data.rows:
            if row.student_id not in students:
                errors[str(row.student_id)] = "Студент не относится к группе проверки"
            elif submitted.count(row.student_id) > 1:
                errors[str(row.student_id)] = "Строка студента повторяется"
            elif row.participation_status == ParticipationStatus.PASSED and row.testing_result is None:
                errors[str(row.student_id)] = "Укажите результат тестирования"
            elif row.participation_status != ParticipationStatus.PASSED and row.testing_result is not None:
                errors[str(row.student_id)] = "Для отсутствующего или недопущенного результат не указывается"
        if students != set(submitted):
            for student_id in students - set(submitted):
                errors[str(student_id)] = "Заполните строку студента"
        if errors:
            raise HTTPException(status_code=422, detail={"message": "Исправьте ошибки в ведомости", "row_errors": errors})
        existing = {
            result.student_id: result
            for result in await self.get_by_test(test.id, limit=100000)
        }
        saved = []
        for row in data.rows:
            entity = existing.get(row.student_id)
            if entity is None:
                entity = TestResult(knowledge_test_id=test.id, student_id=row.student_id)
                self.session.add(entity)
            for key, value in row.model_dump().items():
                setattr(entity, key, value)
            saved.append(entity)
        test.status = KnowledgeTestStatus.COMPLETED if data.complete else KnowledgeTestStatus.IN_PROGRESS
        audit(self.session, actor, "testing.complete" if data.complete else "result.save_sheet", test.id)
        await self.session.commit()
        return saved

    async def complete(self, test_id: int, actor: UserRead):
        require_role(actor, MANAGERS | {UserRole.TEACHER})
        test = await TestingWorkflow(self.session).get_test(test_id, actor, write=True)
        if test.agreement_status != "AGREED" or test.status == KnowledgeTestStatus.CANCELLED:
            raise ConflictError("Проверка не согласована или отменена")
        students = set(
            (
                await self.session.scalars(
                    select(Student.id).where(Student.group_id == test.group_id)
                )
            ).all()
        )
        results = await self.get_by_test(test_id, limit=100000)
        if not students or students != {result.student_id for result in results}:
            raise ValidationError("Заполните статус участия каждого студента группы")
        test.status = KnowledgeTestStatus.COMPLETED
        audit(self.session, actor, "testing.complete", test.id)
        await self.session.commit()
        return test
