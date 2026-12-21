from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import KnowledgeTestStatus
from app.modules.groups.recommendation_schemas import RecommendationRead


class StudyGroupCreate(BaseModel):
    external_id: str | None = Field(default=None, max_length=128)
    name: str = Field(min_length=1, max_length=64)
    admission_year: int | None = Field(default=None, ge=1900, le=3000)
    education_level: Literal["bachelor", "specialist", "master"] | None = None
    study_form: Literal["full_time", "part_time", "extramural"] | None = None
    study_program_id: int | None = Field(default=None, gt=0)
    department_id: int | None = Field(default=None, gt=0)


class StudyGroupRead(StudyGroupCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int


class GroupSave(StudyGroupCreate):
    period_ids: list[int] = Field(default_factory=list, max_length=30)


class StudyProgramCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    code: str | None = Field(default=None, max_length=32)
    faculty_id: int = Field(gt=0)


class DashboardStatistics(BaseModel):
    """Group counts for a dashboard department row."""

    required: int | None = None
    actual: int | None = None


class StudyProgramRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    code: str | None
    faculty_id: int


class GroupTestingSummary(BaseModel):
    id: int
    period_id: int
    discipline_name: str
    scheduled_at: datetime | None
    status: KnowledgeTestStatus


class CourseSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_id: int = Field(gt=0)
    course: int | None = Field(gt=0, le=2147483647, strict=True)


class GroupTestingOverview(StudyGroupRead):
    course_period_id: int | None = None
    course: int | None = None
    course_overridden: bool = False
    testings: list[GroupTestingSummary]
    recommendations: list[RecommendationRead]
    enrolled_period_ids: list[int]
