from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.core.enums import KnowledgeTestStatus, TestingPeriodStatus

AgreementFilter = Literal["UNSCHEDULED", "PROPOSED", "AGREED", "REJECTED"]
ElectronicReportFilter = Literal["MISSING", "SUBMITTED", "APPROVED", "REJECTED"]


def unique_ids(ids: list[int]) -> list[int]:
    if len(set(ids)) != len(ids):
        raise ValueError("Записи в списке не должны повторяться")
    return ids


BatchIds = Annotated[
    list[Annotated[int, Field(gt=0)]],
    Field(min_length=1, max_length=100),
    AfterValidator(unique_ids),
]


class AdminCheckRead(BaseModel):
    id: int
    group_name: str
    discipline_name: str
    period_name: str
    period_status: TestingPeriodStatus
    teacher_name: str | None
    scheduled_at: datetime | None
    room: str | None
    status: KnowledgeTestStatus
    agreement_status: str
    agreement_comment: str | None
    electronic_status: str
    paper_status: str
    electronic_comment: str | None
    paper_comment: str | None
    stage: str


class AdminChecksPage(BaseModel):
    items: list[AdminCheckRead]
    total: int


class KnowledgeTestCreate(BaseModel):
    period_id: int = Field(gt=0)
    group_id: int = Field(gt=0)
    discipline_id: int = Field(gt=0)
    teacher_id: int | None = Field(default=None, gt=0)
    status: KnowledgeTestStatus = KnowledgeTestStatus.PLANNED
    scheduled_at: datetime | None = None


class AssignmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    teacher_id: int
    start_date: date | None
    end_date: date | None
    scheduled_at: datetime | None
    agreement_status: str
    agreement_comment: str | None


class AssignmentsSave(BaseModel):
    teacher_ids: list[int] = Field(min_length=1, max_length=100)
    start_date: date
    end_date: date
    room: str = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_window(self):
        if self.start_date > self.end_date:
            raise ValueError("Начало интервала должно быть не позже окончания")
        if len(set(self.teacher_ids)) != len(self.teacher_ids) or any(
            i <= 0 for i in self.teacher_ids
        ):
            raise ValueError("Выберите различных преподавателей")
        return self


class AssignmentsBatchSave(AssignmentsSave):
    testing_ids: BatchIds


class KnowledgeTestRead(KnowledgeTestCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    assignments: list[AssignmentRead] = Field(default_factory=list)
    agreement_status: str = "PROPOSED"
    agreement_comment: str | None = None
    room: str | None = None


class ScheduleUpdate(BaseModel):
    scheduled_at: datetime | None = None


class ParticipationFields(BaseModel):
    period_id: int = Field(gt=0)
    participates: bool
    discipline_ids: list[int] = Field(default_factory=list, max_length=2)
    reason: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_disciplines(self):
        if self.participates and (
            len(self.discipline_ids) != 2 or len(set(self.discipline_ids)) != 2
        ):
            raise ValueError("Для участвующей группы выберите две различные дисциплины")
        if not self.participates and self.discipline_ids:
            raise ValueError("Для неучаствующей группы дисциплины не выбираются")
        return self


class ParticipationSave(ParticipationFields):
    group_id: int = Field(gt=0)


class ParticipationBatchSave(ParticipationFields):
    group_ids: BatchIds


class ParticipationBatchRead(BaseModel):
    items: list[ParticipationSave]


class ParticipationRead(BaseModel):
    group_id: int
    period_id: int
    participates: bool | None = Field(description="null, если решение ещё не сохранено")
    discipline_ids: list[int] = Field(default_factory=list)
    reason: str | None = None


class AssignmentSave(BaseModel):
    teacher_id: int = Field(gt=0)
    scheduled_at: datetime
    room: str = Field(min_length=1, max_length=100)


class AgreementDecision(BaseModel):
    approved: bool
    comment: str | None = Field(default=None, max_length=2000)


class AgreementSave(AgreementDecision):
    scheduled_at: datetime | None = None


class AgreementBatchSave(AgreementDecision):
    # One time for several checks would double-book the teacher, so scheduled_at is rejected.
    model_config = ConfigDict(extra="forbid")
    testing_ids: BatchIds
