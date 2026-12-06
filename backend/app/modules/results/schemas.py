from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import ParticipationStatus


class TestResultRow(BaseModel):
    student_id: int = Field(gt=0)
    intermediate_result: float | None = Field(default=None, allow_inf_nan=False)
    testing_result: float | None = Field(default=None, allow_inf_nan=False)
    participation_status: ParticipationStatus

    def testing_result_error(self) -> str | None:
        if self.participation_status == ParticipationStatus.PASSED:
            if self.testing_result is None:
                return "Укажите результат прошедшего тестирование студента"
        elif self.testing_result is not None:
            return "Для отсутствующего или недопущенного результат не указывается"
        return None


class TestResultCreate(TestResultRow):
    knowledge_test_id: int = Field(gt=0)


class StatementSave(BaseModel):
    rows: list[dict[str, Any]] = Field(
        description="Вся ведомость. Каждая строка содержит student_id, participation_status "
        "и оценки intermediate_result и testing_result."
    )


class StatementRowError(BaseModel):
    student_id: int | None
    field: str
    message: str
    row_index: int | None = Field(default=None, description="Индекс строки, начиная с нуля")


class StatementErrorResponse(BaseModel):
    detail: list[StatementRowError]


class TestResultRead(TestResultCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int


class TestResultRowSave(BaseModel):
    student_id: int = Field(gt=0)
    intermediate_result: float | None = Field(default=None, allow_inf_nan=False)
    testing_result: float | None = Field(default=None, allow_inf_nan=False)
    participation_status: ParticipationStatus


class ResultSheetSave(BaseModel):
    knowledge_test_id: int = Field(gt=0)
    rows: list[TestResultRowSave]
    complete: bool = False
