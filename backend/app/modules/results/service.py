from typing import Any

from pydantic import ValidationError as SchemaValidationError

from app.core.enums import AssessmentType
from app.core.exceptions import ValidationError
from app.modules.results.assessment import grade_error
from app.modules.results.schemas import (
    StatementRowError,
    TestResultRow,
)

# MySQL stores both grades as single-precision FLOAT.
MAX_GRADE_MAGNITUDE = 3.4028234663852886e38


class InvalidStatementError(ValidationError):
    def __init__(self, errors: list[StatementRowError]):
        super().__init__("Исправьте ошибки в ведомости")
        self.errors = errors


def validate_statement(
    raw_rows: list[dict[str, Any]],
    roster: set[int],
    assessment_type: AssessmentType | None = None,
) -> list[TestResultRow]:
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
            if message := grade_error(value, assessment_type):
                row_errors.setdefault(field, message)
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
