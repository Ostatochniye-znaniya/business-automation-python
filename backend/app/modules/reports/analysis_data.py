from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from app.core.enums import AssessmentType, ParticipationStatus
from app.modules.results.assessment import grade_value


@dataclass(frozen=True)
class ReportPeriod:
    name: str
    academic_year: str
    semester: int
    start_date: date
    end_date: date

    @property
    def previous_term(self) -> str:
        if self.semester == 2:
            return f"Осень {self.academic_year}"
        year = int(self.academic_year[:4])
        return f"Весна {year - 1}/{year}"


@dataclass(frozen=True)
class ReportOrder:
    number: str | None
    date: date
    testing_start: date | None
    testing_end: date | None

    @property
    def reference(self) -> str:
        number = (self.number or "").strip().removeprefix("№").strip()
        suffix = f" № {number}" if number else ""
        return f"от {self.date:%d.%m.%Y}{suffix}"


@dataclass(frozen=True)
class ReportCheck:
    group_id: int
    discipline_id: int
    faculty_id: int | None
    faculty_name: str | None
    program_id: int | None
    program_name: str
    kind: AssessmentType | None
    education_level: str | None = None
    testing_id: int | None = None
    group_number: str = ""
    discipline_name: str = ""
    teachers: tuple[str, ...] = ()
    program_code: str | None = None
    department_name: str | None = None

    @property
    def program_label(self) -> str:
        return (
            " ".join(filter(None, (self.program_code, self.program_name))) or "Программа не указана"
        )


@dataclass(frozen=True)
class StudentOutcome:
    number: int
    participation: ParticipationStatus | None
    interim: str | float | None = None
    result: str | float | None = None


@dataclass(frozen=True)
class CheckResult:
    check: ReportCheck
    total: int
    participants: int
    marks: Counter[int]

    @classmethod
    def from_outcomes(cls, check: ReportCheck, outcomes: list[StudentOutcome]) -> "CheckResult":
        marks = Counter()
        participants = 0
        for row in outcomes:
            if row.participation != ParticipationStatus.PASSED:
                continue
            participants += 1
            if check.kind is not None and (mark := grade_value(row.result, check.kind)) is not None:
                marks[int(mark)] += 1
        return cls(check, len(outcomes), participants, marks)


@dataclass
class Coverage:
    students: set[tuple[int, int]] = field(default_factory=set)
    groups: set[int] = field(default_factory=set)
    disciplines: set[int] = field(default_factory=set)
    programs: set[int] = field(default_factory=set)
    levels: dict[str, set[int]] = field(default_factory=dict)
    checks: Counter = field(default_factory=Counter)
    participation: Counter = field(default_factory=Counter)

    def add(self, check: ReportCheck, outcomes: list[StudentOutcome]) -> None:
        self.groups.add(check.group_id)
        self.disciplines.add(check.discipline_id)
        self.checks[check.kind] += 1
        if check.program_id is not None:
            self.programs.add(check.program_id)
            self.levels.setdefault(check.education_level or "", set()).add(check.program_id)
        self.students.update((check.group_id, row.number) for row in outcomes)
        self.participation.update(row.participation for row in outcomes)


@dataclass
class Grades:
    total: float = 0
    count: int = 0

    def add(self, value: str | float | None, kind: AssessmentType) -> None:
        if (grade := grade_value(value, kind)) is not None:
            self.total += grade
            self.count += 1

    def metric(self, kind: AssessmentType) -> float | None:
        if not self.count:
            return None
        return (100 if kind == AssessmentType.CREDIT else 1) * self.total / self.count


@dataclass
class Comparison:
    interim: Grades = field(default_factory=Grades)
    testing: Grades = field(default_factory=Grades)

    def add(self, outcomes: list[StudentOutcome], kind: AssessmentType) -> None:
        for row in outcomes:
            self.interim.add(row.interim, kind)
            if row.participation == ParticipationStatus.PASSED:
                self.testing.add(row.result, kind)


@dataclass
class FacultyResults:
    name: str
    results: list[CheckResult] = field(default_factory=list)
    coverage: Coverage = field(default_factory=Coverage)
    comparisons: dict[tuple[int | None, AssessmentType], Comparison] = field(default_factory=dict)
    program_names: dict[int | None, str] = field(default_factory=dict)


@dataclass
class Analysis:
    overall: Coverage = field(default_factory=Coverage)
    faculties: dict[int | None, FacultyResults] = field(default_factory=dict)

    def add(self, check: ReportCheck, outcomes: list[StudentOutcome]) -> None:
        faculty = self.faculties.setdefault(
            check.faculty_id, FacultyResults(check.faculty_name or "Подразделение не указано")
        )
        self.overall.add(check, outcomes)
        faculty.coverage.add(check, outcomes)
        faculty.results.append(CheckResult.from_outcomes(check, outcomes))
        if check.kind is not None:
            faculty.program_names[check.program_id] = check.program_label
            comparison = faculty.comparisons.setdefault(
                (check.program_id, check.kind), Comparison()
            )
            comparison.add(outcomes, check.kind)
