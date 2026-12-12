"""Generate analytical reports from both sources of grades in the EF database."""

from collections import defaultdict
from io import BytesIO
from xml.sax.saxutils import escape

from fastapi import HTTPException
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer

from app.db.queries import rows
from app.modules.reports.documents import pdf_font

CANDIDATES = """
    SELECT t.id,t.report_id,t.group_id,t.discipline_id,g.group_number,p.name program,
           p.cypher_of_the_direction program_code,d.name discipline,dep.name department,
           f.faculty_name faculty,r.assessment_type,
           (SELECT GROUP_CONCAT(DISTINCT u.name ORDER BY u.name SEPARATOR ', ')
            FROM discipline_teacher dt JOIN users u ON u.id=dt.responsible_teacher_id
            WHERE dt.discipline_id=d.id) teachers
    FROM testing t JOIN study_groups g ON g.id=t.group_id
    JOIN study_programs p ON p.id=g.study_program_id JOIN disciplines d ON d.id=t.discipline_id
    LEFT JOIN departments dep ON dep.id=p.department_id LEFT JOIN faculties f ON f.id=dep.faculty_id
    LEFT JOIN reports r ON r.id=t.report_id
    WHERE t.semester_id=:sid AND COALESCE(t.status,'') NOT IN ('cancelled','canceled')
      AND (EXISTS(SELECT 1 FROM report_assessment_results a WHERE a.report_id=t.report_id)
        OR EXISTS(SELECT 1 FROM testing_student_results a WHERE a.testing_id=t.id))
    ORDER BY faculty,department,program,g.group_number,d.name,t.id
"""


async def analytical_sections(db, semester_id):
    candidates = await rows(db, CANDIDATES, sid=semester_id)
    if not candidates:
        raise HTTPException(409, "Нет результатов тестирования или промежуточной аттестации")
    interim = defaultdict(dict)
    for row in await rows(
        db,
        """SELECT a.report_id,a.student_number,a.student_name,a.assessment_value
           FROM report_assessment_results a WHERE EXISTS(
             SELECT 1 FROM testing t WHERE t.semester_id=:sid AND t.report_id=a.report_id
           )""",
        sid=semester_id,
    ):
        interim[row["report_id"]][row["student_number"]] = row

    grouped = {}
    testing_to_section = {}
    for check in candidates:
        key = (check["group_id"], check["discipline_id"], check["report_id"])
        grouped.setdefault(key, {**check, "results": {}})
        testing_to_section[check["id"]] = grouped[key]

    for row in await rows(
        db,
        """SELECT a.testing_id,a.student_number,a.student_name,a.result_value
           FROM testing_student_results a JOIN testing t ON t.id=a.testing_id
           WHERE t.semester_id=:sid ORDER BY a.retrieved_at,a.testing_id""",
        sid=semester_id,
    ):
        section = testing_to_section.get(row["testing_id"])
        if section:
            section["results"][row["student_number"]] = row

    groups = set()
    students = set()
    for section in grouped.values():
        grades = interim[section["report_id"]]
        results = section.pop("results")
        section["students"] = []
        groups.add(section["group_id"])
        for number in sorted(grades.keys() | results.keys()):
            grade, result = grades.get(number, {}), results.get(number, {})
            name = grade.get("student_name") or result.get("student_name") or ""
            section["students"].append(
                (number, name, grade.get("assessment_value"), result.get("result_value"))
            )
            students.add((section["group_id"], number))
    return list(grouped.values()), len(groups), len(students)


def render_analytical(label, sections, group_count, student_count):
    buffer = BytesIO()
    font = pdf_font()
    normal = ParagraphStyle("analytical", fontName=font, fontSize=9, leading=13)
    heading = ParagraphStyle("analytical heading", parent=normal, fontSize=12, leading=16)

    def paragraph(value, style=normal):
        return Paragraph(escape(str(value) if value is not None else "—"), style)

    document = SimpleDocTemplate(
        buffer, topMargin=36, bottomMargin=36, leftMargin=42, rightMargin=42
    )
    story = [
        paragraph(f"Аналитический отчёт по проверке остаточных знаний · {label}", heading),
        paragraph(f"Групп — {group_count}. Студентов с результатами — {student_count}."),
    ]
    types = {"exam": "экзамен", "credit": "зачёт", "mixed": "смешанная", "unknown": "не определена"}
    for section in sections:
        story.extend(
            [
                Spacer(1, 15),
                paragraph(f"{section['group_number']} · {section['discipline']}", heading),
                paragraph(
                    " · ".join(
                        value
                        for value in (
                            section["faculty"],
                            section["department"],
                            section["program_code"],
                            section["program"],
                        )
                        if value
                    )
                ),
                paragraph(
                    f"Преподаватели — {section['teachers'] or '—'}. "
                    f"Форма контроля — {types.get(section['assessment_type'], 'не определена')}."
                ),
                Spacer(1, 6),
            ]
        )
        header = ("№", "ФИО студента", "Промежуточная аттестация", "Проверка остаточных знаний")
        table = [[paragraph(value) for value in line] for line in (header, *section["students"])]
        story.append(
            LongTable(
                table,
                colWidths=(30, 230, 110, 110),
                repeatRows=1,
                splitInRow=1,
                style=[
                    ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.grey),
                ],
            )
        )
    document.build(story)
    return buffer.getvalue()
