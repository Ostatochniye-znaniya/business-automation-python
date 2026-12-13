from datetime import date
from io import BytesIO

from pypdf import PdfReader

from app.core.enums import AssessmentType, ParticipationStatus
from app.modules.reports.analysis_data import Analysis, ReportCheck, ReportPeriod, StudentOutcome
from app.modules.reports.analytical_pdf import analytical_pdf


def test_report_counts_students_once_and_lists_actual_pages_in_contents():
    report = Analysis()
    for faculty in range(24):
        for discipline in (1, 2):
            report.add(
                ReportCheck(
                    group_id=faculty,
                    discipline_id=discipline,
                    faculty_id=faculty,
                    faculty_name=f"Факультет {faculty:02} — образовательные программы",
                    program_id=faculty,
                    program_name="Информационные системы",
                    kind=AssessmentType.EXAM,
                    education_level="bachelor",
                ),
                [
                    StudentOutcome(1, ParticipationStatus.PASSED, "5", "4"),
                    StudentOutcome(2, ParticipationStatus.ABSENT, "3"),
                ],
            )
    assert len(report.overall.students) == 48
    assert report.overall.participation.total() == 96
    assert report.overall.checks.total() == 48
    assert len(report.overall.disciplines) == 2

    date_range = ReportPeriod("Весна 2026", "2025/2026", 2, date(2026, 2, 1), date(2026, 6, 15))
    output = analytical_pdf(date_range, None, report)
    pages = [page.extract_text(extraction_mode="layout") for page in PdfReader(BytesIO(output)).pages]
    expected = [
        "Таблица 1. Студенты и участие в проверках",
        "Таблица 2. Группы, дисциплины и формы контроля",
        "Таблица 3. Охват образовательных программ",
        "Сравнение промежуточной аттестации и ПОЗ",
    ]
    for heading in expected:
        entry = next(line for line in pages[1].splitlines() if line.startswith(heading))
        page_number = int(entry.split()[-1])
        assert heading in pages[page_number - 1]
