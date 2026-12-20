from collections import Counter
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (
    KeepTogether,
    LongTable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

from app.core.enums import AssessmentType, ParticipationStatus
from app.modules.reports.analysis_data import Analysis, CheckResult, ReportOrder, ReportPeriod
from app.modules.reports.documents import pdf_font
from app.modules.results.assessment import GRADES

TITLE = "Аналитический отчёт по результатам проверки остаточных знаний"
ASSESSMENT_LABELS = {
    AssessmentType.EXAM: "Экзамен",
    AssessmentType.CREDIT: "Зачёт",
    AssessmentType.GRADED_CREDIT: "Дифф. зачёт",
}
LEVELS = ("bachelor", "specialist", "master")


class ReportDocument(SimpleDocTemplate):
    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph) and flowable.style.name == "Section":
            self.notify("TOCEntry", (0, flowable.getPlainText(), self.page))


def decimal(value: float | None, suffix: str = "", *, signed: bool = False) -> str:
    if value is None:
        return "—"
    value = round(value, 2) or 0
    return format(value, "+.2f" if signed and value else ".2f").replace(".", ",") + suffix


def distribution(result: CheckResult) -> str:
    if not result.participants:
        return "Нет данных" if not result.total else "Нет отметок о явке"
    kind = result.check.kind
    if kind is None:
        return "Форма контроля не указана"
    if kind == AssessmentType.CREDIT:
        lines = [f"Зачтено — {result.marks[1]}", f"Не зачтено — {result.marks[0]}"]
    else:
        parts = [f"«{grade}» — {result.marks[grade]}" for grade in reversed(GRADES[kind])]
        lines = [", ".join(parts[:2]), ", ".join(parts[2:])]
    missing = result.participants - result.marks.total()
    if missing:
        lines.append(f"без корректной оценки — {missing}")
    return "\n".join(lines)


def conclusions(report: Analysis) -> list[str]:
    data = report.overall
    counts = data.participation
    passed = counts[ParticipationStatus.PASSED]
    lines = [
        f"Завершено проверок — {data.checks.total()}. Число учебных групп — {len(data.groups)}, "
        f"дисциплин — {len(data.disciplines)}, образовательных программ — {len(data.programs)}."
    ]
    if not counts.total():
        return [*lines, "В ведомостях нет записей для расчёта явки и результатов."]
    measure = "Доля записей с подтверждённой явкой" if counts[None] else "Явка по ведомостям"
    attendance = (
        f"{measure} составила {decimal(100 * passed / counts.total(), '%')} "
        f"({passed} из {counts.total()}). Неявок — {counts[ParticipationStatus.ABSENT]}, "
        f"недопусков — {counts[ParticipationStatus.NOT_ADMITTED]}."
    )
    if counts[None]:
        attendance += f" Число записей без статуса участия — {counts[None]}."
    lines.append(attendance)
    marks = Counter()
    for faculty in report.faculties.values():
        for result in faculty.results:
            marks.update(result.marks)
    # The two scales are disjoint: credits use 0/1, graded checks use 2–5.
    graded = sum(marks[n] for n in GRADES[AssessmentType.EXAM])
    credits = marks[0] + marks[1]
    if graded:
        good = marks[4] + marks[5]
        lines.append(
            f"На экзаменах и дифференцированных зачётах доля оценок «4» и «5» составила "
            f"{decimal(100 * good / graded, '%')} ({good} из {graded}). "
            f"Неудовлетворительных оценок — {marks[2]}."
        )
    if credits:
        lines.append(
            f"Доля положительных результатов на зачётах составила "
            f"{decimal(100 * marks[1] / credits, '%')} ({marks[1]} из {credits})."
        )
    if passed > marks.total():
        lines.append(
            f"При расчёте долей по оценкам исключено записей — {passed - marks.total()}. "
            "В этих строках не определена форма контроля или отсутствует корректная оценка."
        )
    return lines


def analytical_pdf(period: ReportPeriod, order: ReportOrder | None, report: Analysis) -> bytes:
    output = BytesIO()
    doc = ReportDocument(
        output,
        pagesize=landscape(A4),
        leftMargin=34,
        rightMargin=34,
        topMargin=36,
        bottomMargin=36,
        title=TITLE,
    )
    font = pdf_font()
    body = ParagraphStyle("Body", fontName=font, fontSize=10, leading=14, spaceAfter=5)
    title = ParagraphStyle("Title", parent=body, fontSize=24, leading=30, spaceAfter=18)
    heading = ParagraphStyle(
        "Heading",
        parent=body,
        fontSize=13,
        leading=17,
        spaceBefore=12,
        spaceAfter=7,
        keepWithNext=True,
    )
    section = ParagraphStyle("Section", parent=heading)
    lead = ParagraphStyle("Lead", parent=body, keepWithNext=True)
    cell = ParagraphStyle("Cell", parent=body, fontSize=9, leading=12)
    detail_cell = ParagraphStyle(
        "DetailCell", parent=cell, fontSize=8, leading=10, embeddedHyphenation=1
    )
    toc = TableOfContents()
    toc.levelStyles = [ParagraphStyle("Contents", parent=body, leading=22, leftIndent=0)]
    toc.dotsMinLevel = 0

    def p(value, style=body):
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)

    def table(headers, rows, widths, *, style=cell, padding=6):
        data = [[p(value, style) for value in row] for row in [headers, *rows]]
        result = LongTable(data, colWidths=widths, repeatRows=1, hAlign="LEFT", splitInRow=1)
        result.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dce8f4")),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#f4f7fa")],
                    ),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.35, colors.HexColor("#c8d3df")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), padding),
                    ("RIGHTPADDING", (0, 0), (-1, -1), padding),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        return result

    def interval(start, end):
        return f"{start:%d.%m.%Y} – {end:%d.%m.%Y}"

    story = [
        p("Московский политехнический университет"),
        Spacer(1, 64),
        p(TITLE, title),
        p(f"Семестр проверки — {period.name} · учебный год {period.academic_year}"),
        p(f"Семестр изучения дисциплин — {period.previous_term}"),
        p(f"Календарные границы семестра — {interval(period.start_date, period.end_date)}"),
    ]
    if order:
        story.append(p(f"Приказ {order.reference}"))
    if order and order.testing_start and order.testing_end:
        story.append(
            p(f"Даты тестирования по приказу — {interval(order.testing_start, order.testing_end)}")
        )
    else:
        story.append(p("Даты тестирования по приказу не указаны."))
    data = report.overall
    basis = (
        f"Основанием для проведения проверки служит приказ университета {order.reference}."
        if order
        else "В системе отсутствует утверждённый приказ за выбранный семестр."
    )
    story.extend(
        [
            PageBreak(),
            p("Оглавление", title),
            toc,
            Spacer(1, 18),
            p("Введение", section),
            p(
                f"Настоящий отчёт содержит результаты проверки остаточных знаний (ПОЗ) "
                f"обучающихся Московского политехнического университета за период «{period.name}». "
                f"{basis}"
            ),
            p(
                "Цель проверки — оценить, в какой мере обучающиеся сохранили знания по ранее "
                "изученным дисциплинам. Результаты ПОЗ сопоставляются с доступными результатами "
                f"промежуточной аттестации (ПА) за предыдущий семестр «{period.previous_term}»."
            ),
            p(
                f"В анализ включены только завершённые ведомости. Количество ведомостей — "
                f"{data.checks.total()}, численность обучающихся по спискам групп — {len(data.students)}. "
                "Сведения по образовательным программам, кафедрам и учебным группам приведены в таблице 4."
            ),
            PageBreak(),
        ]
    )

    faculties = sorted(report.faculties.values(), key=lambda item: item.name.casefold())
    coverage = [(f.name, f.coverage) for f in faculties] + [
        ("Итого по университету", report.overall)
    ]

    def participation_row(name, data):
        total = data.participation.total()

        def value(status):
            count = data.participation[status]
            return f"{count} ({decimal(100 * count / total, '%')})" if total else "—"

        return [
            name,
            len(data.students),
            total,
            value(ParticipationStatus.PASSED),
            value(ParticipationStatus.ABSENT),
            value(ParticipationStatus.NOT_ADMITTED),
            value(None),
        ]

    story.extend(
        [
            p("Таблица 1. Студенты и участие в проверках", section),
            p(
                "Учтены завершённые ведомости. Численность показывает уникальные позиции студентов "
                "внутри группы. Участия и доли считаются по строкам ведомостей. "
                "Один студент может участвовать в проверках по нескольким дисциплинам."
            ),
            table(
                [
                    "Факультет / институт",
                    "Студенты",
                    "Участия",
                    "Прошли ПОЗ",
                    "Не явились",
                    "Не допущены",
                    "Статус не отмечен",
                ],
                [participation_row(name, data) for name, data in coverage],
                [235, 65, 65, 95, 95, 95, 105],
            ),
            p("Таблица 2. Группы, дисциплины и формы контроля", section),
            p(
                "Формы контроля подсчитаны по проверкам. Дисциплина считается один раз в каждом итоге."
            ),
            table(
                [
                    "Факультет / институт",
                    "Группы",
                    "Дисциплины",
                    "Проверки",
                    "Экзамен",
                    "Зачёт",
                    "Дифф. зачёт",
                    "Форма не указана",
                ],
                [
                    [
                        name,
                        len(data.groups),
                        len(data.disciplines),
                        data.checks.total(),
                        *(data.checks[kind] for kind in AssessmentType),
                        data.checks[None],
                    ]
                    for name, data in coverage
                ],
                [235, 62, 84, 69, 68, 61, 80, 96],
            ),
            p("Таблица 3. Охват образовательных программ", section),
            p(
                "Программа входит в итог один раз. В разбивке она может встречаться на нескольких уровнях."
            ),
            table(
                [
                    "Факультет / институт",
                    "Всего программ",
                    "Бакалавриат",
                    "Специалитет",
                    "Магистратура",
                    "Уровень не указан",
                ],
                [
                    [
                        name,
                        len(data.programs),
                        *(len(data.levels.get(level, ())) for level in LEVELS),
                        len(
                            set().union(
                                *(ids for level, ids in data.levels.items() if level not in LEVELS)
                            )
                        ),
                    ]
                    for name, data in coverage
                ],
                [235, 115, 100, 100, 100, 105],
            ),
            p("Сравнение промежуточной аттестации и ПОЗ", section),
            p(
                "Для экзамена и дифференцированного зачёта приведён средний балл, "
                "для обычного зачёта — доля зачтённых. В скобках указано число оценок. "
                "Разница равна ПОЗ минус ПА и выражена в баллах или процентных пунктах. "
                "В расчёт входят известные оценки. Для ПОЗ учитываются оценки прошедших проверку.",
                lead,
            ),
        ]
    )
    for faculty in faculties:
        story.append(p(faculty.name, heading))
        comparison_rows = []
        for (program, kind), comparison in sorted(
            faculty.comparisons.items(),
            key=lambda item: (
                faculty.program_names[item[0][0]].casefold(),
                item[0][1].value,
            ),
        ):
            interim = comparison.interim.metric(kind)
            testing = comparison.testing.metric(kind)
            delta = None if interim is None or testing is None else testing - interim
            suffix = "%" if kind == AssessmentType.CREDIT else ""
            comparison_rows.append(
                [
                    faculty.program_names[program],
                    ASSESSMENT_LABELS[kind],
                    "—"
                    if interim is None
                    else f"{decimal(interim, suffix)} ({comparison.interim.count})",
                    "—"
                    if testing is None
                    else f"{decimal(testing, suffix)} ({comparison.testing.count})",
                    decimal(delta, " п.п." if suffix else "", signed=True),
                ]
            )
        if comparison_rows:
            story.append(
                table(
                    ["Образовательная программа", "Форма контроля", "ПА", "ПОЗ", "Разница"],
                    comparison_rows,
                    [365, 108, 89, 89, 104],
                )
            )
        else:
            story.append(p("В завершённых ведомостях форма контроля не указана."))

    story.extend(
        [
            PageBreak(),
            p("Таблица 4. Результаты по группам, дисциплинам и преподавателям", section),
            p(
                "Каждая строка соответствует одной проверке. Явка показывает число участников "
                "из общего числа записей в ведомости. В распределение входят только оценки ПОЗ."
            ),
        ]
    )
    for faculty in faculties:
        story.append(p(faculty.name, heading))
        details = []
        for result in sorted(
            faculty.results,
            key=lambda item: (
                item.check.program_label.casefold(),
                item.check.group_number or "",
                (item.check.discipline_name or "").casefold(),
            ),
        ):
            check = result.check
            details.append(
                [
                    check.testing_id or "—",
                    check.group_number or f"№ {check.group_id}",
                    check.program_code or "—",
                    check.program_name or "—",
                    check.department_name or "—",
                    check.discipline_name or f"№ {check.discipline_id}",
                    "\n".join(check.teachers) or "Не указаны",
                    ASSESSMENT_LABELS.get(check.kind, "Не указана"),
                    f"{result.participants} из {result.total}" if result.total else "—",
                    distribution(result),
                ]
            )
        story.append(
            table(
                [
                    "№ ПОЗ",
                    "Группа",
                    "Шифр направления",
                    "Образовательная\nпрограмма",
                    "Кафедра",
                    "Дисциплина",
                    "Преподаватели",
                    "Форма контроля",
                    "Явка",
                    "Распределение результатов ПОЗ",
                ],
                details,
                [36, 46, 64, 138, 85, 90, 107, 60, 45, 84],
                style=detail_cell,
                padding=3,
            )
        )
    story.append(
        KeepTogether([p("Заключение", section), *[p(line) for line in conclusions(report)]])
    )

    def footer(canvas, document):
        canvas.setFont(font, 9)
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 21, str(document.page))

    doc.multiBuild(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
