from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "ADMIN"
    LPR = "LPR"
    DEPARTMENT_HEAD = "DEPARTMENT_HEAD"
    DEPARTMENT_RESPONSIBLE = "DEPARTMENT_RESPONSIBLE"
    CHAIR_HEAD = "CHAIR_HEAD"
    CHAIR_RESPONSIBLE = "CHAIR_RESPONSIBLE"
    TEACHER = "TEACHER"
    GUEST = "GUEST"


class DepartmentType(StrEnum):
    UNIVERSITY = "UNIVERSITY"
    INSTITUTE = "INSTITUTE"
    FACULTY = "FACULTY"
    DEPARTMENT = "DEPARTMENT"


class TestingPeriodStatus(StrEnum):
    DRAFT = "DRAFT"
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class ParticipationStatus(StrEnum):
    PASSED = "PASSED"
    ABSENT = "ABSENT"
    NOT_ADMITTED = "NOT_ADMITTED"


class AssessmentType(StrEnum):
    EXAM = "EXAM"
    CREDIT = "CREDIT"
    GRADED_CREDIT = "GRADED_CREDIT"


class KnowledgeTestStatus(StrEnum):
    PLANNED = "PLANNED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
