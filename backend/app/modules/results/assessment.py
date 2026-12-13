from app.core.enums import AssessmentType

GRADES = {
    AssessmentType.EXAM: (2, 3, 4, 5),
    AssessmentType.CREDIT: (0, 1),
    AssessmentType.GRADED_CREDIT: (2, 3, 4, 5),
}


def assessment_type(value: str | None) -> AssessmentType | None:
    if value is None:
        return None
    normalized = " ".join(value.casefold().replace("ё", "е").split())
    return {
        "exam": AssessmentType.EXAM,
        "экзамен": AssessmentType.EXAM,
        "credit": AssessmentType.CREDIT,
        "зачет": AssessmentType.CREDIT,
        "graded_credit": AssessmentType.GRADED_CREDIT,
        "дифференцированный зачет": AssessmentType.GRADED_CREDIT,
        "дифф. зачет": AssessmentType.GRADED_CREDIT,
    }.get(normalized)


def grade_value(value: str | float | None, kind: AssessmentType) -> float | None:
    if value is None:
        return None
    normalized = " ".join(str(value).casefold().replace("ё", "е").split())
    if kind == AssessmentType.CREDIT:
        if normalized in {"зачтено", "зачет"}:
            return 1
        if normalized in {"не зачтено", "незачет", "не зачет"}:
            return 0
    try:
        number = float(normalized.replace(",", "."))
    except ValueError:
        return None
    return number if number in GRADES[kind] else None


def grade_error(value: float | None, kind: AssessmentType | None) -> str | None:
    if value is None or kind is None or value in GRADES[kind]:
        return None
    if kind == AssessmentType.CREDIT:
        return "Для зачёта укажите 1 (зачтено) или 0 (не зачтено)"
    return "Укажите целую оценку от 2 до 5"
