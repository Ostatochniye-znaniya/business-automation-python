from pydantic import BaseModel, Field, computed_field


class CheckStatistics(BaseModel):
    id: int
    discipline_id: int
    discipline_name: str
    passed: int
    absent: int
    not_admitted: int


class GroupStatistics(BaseModel):
    id: int
    name: str
    student_count: int
    checks: list[CheckStatistics] = Field(default_factory=list)

    @computed_field
    @property
    def check_count(self) -> int:
        return len(self.checks)

    @computed_field
    @property
    def passed(self) -> int:
        return sum(check.passed for check in self.checks)

    @computed_field
    @property
    def absent(self) -> int:
        return sum(check.absent for check in self.checks)

    @computed_field
    @property
    def not_admitted(self) -> int:
        return sum(check.not_admitted for check in self.checks)


class ProgramStatistics(BaseModel):
    id: int
    name: str
    code: str | None
    groups: list[GroupStatistics] = Field(default_factory=list)


class FacultyStatistics(BaseModel):
    period_id: int
    faculty_id: int
    faculty_name: str
    programs: list[ProgramStatistics]
