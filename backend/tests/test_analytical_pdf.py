from datetime import date
from io import BytesIO

from pypdf import PdfReader

from app.core.enums import AssessmentType, ParticipationStatus
from app.db.queries import execute, rows
from app.modules.reports.analysis_data import (
    Analysis,
    ReportCheck,
    ReportOrder,
    ReportPeriod,
    StudentOutcome,
)
from app.modules.reports.analytical_pdf import analytical_pdf, conclusions, distribution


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
    pages = [
        page.extract_text(extraction_mode="layout") for page in PdfReader(BytesIO(output)).pages
    ]
    assert "отсутствует утверждённый приказ" in pages[1]
    expected = [
        "Введение",
        "Таблица 1. Студенты и участие в проверках",
        "Таблица 2. Группы, дисциплины и формы контроля",
        "Таблица 3. Охват образовательных программ",
        "Сравнение промежуточной аттестации и ПОЗ",
        "Таблица 4. Результаты по группам, дисциплинам и преподавателям",
        "Заключение",
    ]
    for heading in expected:
        entry = next(line for line in pages[1].splitlines() if line.startswith(heading))
        page_number = int(entry.split()[-1])
        assert heading in pages[page_number - 1]


def test_introduction_repeats_order_reference_from_cover():
    period = ReportPeriod("Осень 2026", "2026/2027", 1, date(2026, 9, 1), date(2027, 1, 31))
    order = ReportOrder("№ 579-ОД", date(2026, 9, 15), None, None)
    report = Analysis()
    report.add(ReportCheck(1, 1, None, None, None, "", None), [])
    pdf = PdfReader(BytesIO(analytical_pdf(period, order, report)))
    for page in pdf.pages[:2]:
        text = " ".join(page.extract_text().split())
        assert "от 15.09.2026 № 579-ОД" in text
    assert "Основанием для проведения проверки" in " ".join(pdf.pages[1].extract_text().split())


def test_distribution_keeps_missing_marks_separate_from_failures():
    report = Analysis()
    for kind in (AssessmentType.CREDIT, None):
        report.add(
            ReportCheck(1, 1, None, None, None, "", kind),
            [
                StudentOutcome(1, ParticipationStatus.PASSED, result="зачтено"),
                StudentOutcome(2, ParticipationStatus.PASSED, result=0),
                StudentOutcome(3, ParticipationStatus.PASSED, result="?"),
                StudentOutcome(4, ParticipationStatus.NOT_ADMITTED, result="1"),
                StudentOutcome(5, ParticipationStatus.ABSENT),
            ],
        )
    credit, unknown = report.faculties[None].results
    assert credit.participants == 3
    assert credit.marks == {1: 1, 0: 1}
    assert "без корректной оценки — 1" in distribution(credit)
    assert not unknown.marks
    assert "Форма контроля не указана" in distribution(unknown)
    summary = " ".join(conclusions(report))
    assert "50,00% (1 из 2)" in summary
    assert "6 из 10" in summary
    assert "исключено записей — 4" in summary
    assert "нет записей" in conclusions(Analysis())[-1]


async def test_summary_lists_approved_teachers_once_per_completed_check(
    client, workflow, db_session
):
    period = await execute(
        db_session,
        "INSERT INTO semesters(semester_year, semester_part, year_part) VALUES (2020,1,1)",
    )
    first, second = await rows(
        db_session,
        """SELECT t.id, t.report_id, g.group_number, d.name
           FROM testing t JOIN study_groups g ON g.id=t.group_id
           JOIN disciplines d ON d.id=t.discipline_id
           WHERE t.status='InProgress' ORDER BY t.group_id, t.id LIMIT 2""",
    )
    for check in (first, second):
        await execute(
            db_session,
            "UPDATE testing SET status='Completed', semester_id=:s WHERE id=:i",
            s=period.lastrowid,
            i=check["id"],
        )
        await execute(
            db_session,
            "UPDATE reports SET assessment_type='exam' WHERE id=:i",
            i=check["report_id"],
        )
        await execute(
            db_session,
            """INSERT INTO testing_student_results
               (testing_id, student_number, student_name, result_value, source_system, retrieved_at)
               VALUES (:i, 1, 'Студент', '4', 'test', UTC_TIMESTAMP())""",
            i=check["id"],
        )
    for name, status in [("Соколов", "approved"), ("Орлов", "rejected")]:
        teacher = await execute(db_session, "INSERT INTO users(name) VALUES (:n)", n=name)
        await execute(
            db_session,
            """INSERT INTO testing_teacher_approval(testing_id, teacher_id, status)
               VALUES (:i, :u, :s)""",
            i=first["id"],
            u=teacher.lastrowid,
            s=status,
        )
    # Legacy checks only carry the teacher in reports.
    await execute(
        db_session, "DELETE FROM testing_teacher_approval WHERE testing_id=:i", i=second["id"]
    )
    workflow["actor"] = workflow["lpr"]
    response = await client.get(f"/api/exports/summary/{period.lastrowid}.pdf")
    assert response.status_code == 200, response.text[:120]
    pdf = PdfReader(BytesIO(response.content))
    text = " ".join(" ".join(page.extract_text() for page in pdf.pages).split())
    assert "Завершено проверок — 2" in text
    assert "2 из 6" in text
    assert "100,00% (2 из 2)" in text
    assert text.count(first["group_number"]) == 2
    details = text.rsplit("Таблица 4.", 1)[-1]
    assert "Шифр направления" in details
    assert "Образовательная программа" in details
    assert "Кафедра" in details
    assert details.count("09.03.04") == 2
    assert details.count("Программная инженерия") == 2
    assert details.count("Информационные системы") == 2
    assert first["name"] in text and second["name"] in text
    assert text.count(workflow["teacher"].full_name) == 2
    assert "Соколов" in text and "Орлов" not in text
