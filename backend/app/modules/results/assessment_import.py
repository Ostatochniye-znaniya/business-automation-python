"""Import intermediate assessments from a discipline performance report."""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from io import BytesIO
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook

from app.core.enums import AssessmentType
from app.modules.results.assessment import assessment_type

MAX_BYTES = 5 * 1024 * 1024
HEADERS = ("фио", "учебная группа", "вид контроля", "дисциплина", "оценка (успеваемость)")
MARKS = {"удовлетворительно": 3, "хорошо": 4, "отлично": 5, "3": 3, "4": 4, "5": 5}


def normalized(value: object) -> str:
    return " ".join(str(value).casefold().replace("ё", "е").split()) if value is not None else ""


@dataclass
class Assessments:
    # Normalized name -> (Excel row number, mark). Excel numbering is not roster numbering.
    grades: dict[str, tuple[int, int]] = field(default_factory=dict)
    kind: AssessmentType | None = None
    projects: int = 0
    other_grades: int = 0
    other_checks: int = 0
    duplicates: int = 0


def parse_rows(rows, group: str, discipline: str) -> Assessments:
    headers = [normalized(cell) for cell in next(rows, ())]
    if "оценка" in headers and HEADERS[-1] not in headers:
        headers[headers.index("оценка")] = HEADERS[-1]
    for header in HEADERS:
        if headers.count(header) != 1:
            raise HTTPException(422, f"В первой строке нужен один столбец «{header}»")
    columns = [headers.index(header) for header in HEADERS]
    target = normalized(group), normalized(discipline)
    data = Assessments()
    for line, row in enumerate(rows, 2):
        if line > 10001:
            raise HTTPException(422, "В таблице должно быть не более 10 000 строк данных")
        name, number, control, subject, value = (
            normalized(row[i]) if i < len(row) else "" for i in columns
        )
        if not any((name, number, control, subject, value)):
            continue
        if (number, subject) != target:
            data.other_checks += 1
            continue
        if re.search(r"\bкурсов\w*\s+проект\w*\b", control) or control == "кп":
            data.projects += 1
            continue
        grade = MARKS.get(re.sub(r"^([345])[.,]0+$", r"\1", value))
        if grade is None:
            data.other_grades += 1
            continue
        if not name or not control:
            raise HTTPException(422, f"Строка {line} — заполните ФИО и вид контроля")
        kind = assessment_type(control)
        if kind == AssessmentType.CREDIT or (kind and data.kind and kind != data.kind):
            raise HTTPException(422, f"Строка {line} — несовместимая форма контроля")
        data.kind = kind or data.kind
        if name in data.grades:
            previous, mark = data.grades[name]
            if mark != grade:
                raise HTTPException(
                    422, f"В строках {previous} и {line} разные оценки для одного ФИО"
                )
            data.duplicates += 1
            continue
        data.grades[name] = (line, grade)
    if not data.grades:
        raise HTTPException(422, f"Нет оценок 3–5 без курсовых проектов для {group} — {discipline}")
    return data


def read_assessments(content: bytes, group: str, discipline: str) -> Assessments:
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "Максимальный размер файла — 5 МБ")
    try:
        stream = BytesIO(content)
        with ZipFile(stream) as archive:
            if sum(item.file_size for item in archive.infolist()) > 50 * 1024 * 1024:
                raise HTTPException(413, "Слишком большой объём данных в XLSX")
        book = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
        try:
            sheet = book["Шаблон"] if "Шаблон" in book.sheetnames else book.active
            if (sheet.max_column or 0) > 256:
                raise HTTPException(422, "В таблице должно быть не более 256 столбцов")
            return parse_rows(sheet.values, group, discipline)
        finally:
            book.close()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "Не удалось прочитать отчёт XLSX") from exc


def match_grades(data: Assessments, roster: dict[int, str], existing: dict):
    numbers = defaultdict(list)
    for number, name in roster.items():
        numbers[normalized(name)].append(number)
    additions = {}
    unmatched = []
    present = 0
    for name, (line, grade) in data.grades.items():
        matches = numbers.get(name, [])
        if len(matches) != 1:
            unmatched.append(line)
        elif matches[0] in existing:
            present += 1
        else:
            additions[matches[0]] = grade
    return additions, {
        "added": len(additions),
        "existing": present,
        "unmatched_rows": unmatched,
        "projects": data.projects,
        "other_grades": data.other_grades,
        "other_checks": data.other_checks,
        "duplicates": data.duplicates,
    }
