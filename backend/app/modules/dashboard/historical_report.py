"""Importer for the published spring 2024 Moscow Polytech report, not arbitrary PDFs."""

import base64
import re
from datetime import UTC, datetime
from io import BytesIO
from xml.sax.saxutils import escape

from pypdf import PdfReader, PdfWriter
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate

from app.core.exceptions import ValidationError
from app.modules.reports.documents import pdf_font

SUMMARY_KEYS = (
    "GroupCount",
    "GroupDisciplineCount",
    "ExamCount",
    "CreditCount",
    "ProgramCount",
    "BachelorProgramCount",
    "SpecialistProgramCount",
    "MasterProgramCount",
)
METRIC = re.compile(
    r"(?<![\d.,])(\d+(?:[,.]\d+)?%?)\s+(\d+(?:[,.]\d+)?%?)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)(?!\d)"
)
HEADING = re.compile(
    r"Таблица\s+(\d+)\s*[–-]\s*Результаты проверки ОЗ обучающихся\s+(\S+).*?«(экзамен|зач[её]т)»",
    re.I,
)
ROW = re.compile(r"\b(\d+\.\d+)\.\s+(\d{3}-\d{3,4})\b")


def normalize(value):
    return " ".join(value.split())


def require(condition):
    if not condition:
        raise ValidationError(
            "Структура или контрольные суммы отчёта за весну 2024 года не совпадают"
        )


def section_rows(text, pattern):
    matches = list(pattern.finditer(text))
    for i, m in enumerate(matches):
        yield m, text[m.end() : matches[i + 1].start() if i + 1 < len(matches) else None].strip()


def parse_pages(pages):
    require(len(pages) == 93 and "Приложение 12" in pages[90])
    body = [re.sub(r"^\s*\d+\s+", "", page) for page in pages]
    attendance = re.findall(r"(?m)^\d+ (\S+) (\d+) ([\d,]+%) ([\d,]+%) ([\d,]+%)", body[3])
    numbers = re.findall(r"(?m)^\d+ \S+ (\d+) ([\d-]+) ([\d-]+) ([\d-]+)", body[4])
    require(len(attendance) == 10 and len(numbers) == 20)
    totals = re.findall(r"Итого:\s+(\d+) (\d+) (\d+) (\d+)", body[4])
    require(len(totals) == 2)
    aggregate = {
        "Period": "Весенний семестр 2023/2024 учебного года",
        "GeneratedAt": datetime.now(UTC).isoformat(),
        "IntroductionParagraphs": [normalize(body[2] + " " + body[3].split("Таблица 1")[0])],
        "ConclusionParagraphs": [normalize(body[38])],
        "Faculties": [],
        "Appendices": [],
        "AssessmentTables": [],
    }
    for key, value in zip(SUMMARY_KEYS, totals[0] + totals[1], strict=True):
        aggregate["Total" + key] = int(value)
    percentages = re.search(r"8993\s+([\d,]+%)\s+([\d,]+%)\s+([\d,]+%)", body[3])
    require(percentages)
    aggregate.update(
        TotalRosterCount=8993,
        ParticipationPercent=percentages[1],
        NotAdmittedPercent=percentages[2],
        AbsentPercent=percentages[3],
    )
    for n, paragraph in enumerate(
        [
            body[3].split("8993")[-1].split("%")[-1],
            body[4].split("139", 1)[-1].split("Таблица 3")[0],
            body[4].split("Итого:")[-1].split("\n", 1)[-1],
        ],
        1,
    ):
        aggregate[f"SummaryAfterTable{n}Paragraphs"] = [normalize(paragraph)]
    appendix_parts = re.split(r"Приложение\s+\d+\s*\n", "\n".join(body[44:]))[1:]
    require(len(appendix_parts) == 10)
    abbrs = []
    for match, description in section_rows(
        "\n".join(body[42:44]), re.compile(r"(?m)^(\d+) +(?=\S)")
    ):
        abbrs.append(dict(Number=int(match[1]), SourceText=normalize(description)))
    require(len(abbrs) == 55)
    aggregate["Abbreviations"] = abbrs
    narrative = normalize(" ".join(body[5:38]))
    headings = list(HEADING.finditer(narrative))
    require([int(h[1]) for h in headings] == list(range(4, 24)))
    for i, (abbr, roster, passed, excluded, absent) in enumerate(attendance):
        part = appendix_parts[i]
        name = normalize(part.split("№", 1)[0])
        overview = narrative[: headings[2 * i].start()].rsplit(
            "Результаты проверки остаточных знаний", 1
        )[-1]
        fac = dict(
            Abbreviation=abbr,
            Name=name,
            OverviewParagraphs=[overview],
            RosterCount=int(roster),
            ParticipationPercent=passed,
            NotAdmittedPercent=excluded,
            AbsentPercent=absent,
        )
        for key, value in zip(SUMMARY_KEYS, numbers[i] + numbers[i + 10], strict=True):
            fac[key] = None if value == "-" else int(value)
        aggregate["Faculties"].append(fac)
        groups = [
            dict(GroupName=re.sub(r"\s", "", m[1]), SourceDetails=normalize(desc))
            for m, desc in section_rows(part, re.compile(r"(?m)^\s*\d+\s+(\d{3}-\s*\d{3,4})\b"))
        ]
        require(len(groups) == fac["GroupCount"])
        aggregate["Appendices"].append(dict(Number=i + 3, FacultyAbbreviation=abbr, Groups=groups))
    for heading, section in section_rows(narrative, HEADING):
        number = int(heading[1])
        fac = aggregate["Faculties"][(number - 4) // 2]
        credit = heading[3].startswith("зач")
        results = []
        for m, value in section_rows(section, ROW):
            metrics = METRIC.search(value)
            require(metrics and metrics.start() > 0)
            first, second, roster, passed, excluded, absent = metrics.groups()
            results.append(
                dict(
                    Number=m[1],
                    GroupName=m[2],
                    DisciplineName=value[: metrics.start()].strip(),
                    FirstResult=first,
                    SecondResult=second,
                    RosterCount=int(roster),
                    PassedCount=int(passed),
                    NotAdmittedCount=int(excluded),
                    AbsentCount=int(absent),
                )
            )
        require(len(results) == fac["CreditCount" if credit else "ExamCount"])
        aggregate["AssessmentTables"].append(
            dict(
                TableNumber=number,
                FacultyAbbreviation=fac["Abbreviation"],
                AssessmentType="зачёт" if credit else "экзамен",
                DiscussionParagraphs=[section[: ROW.search(section).start()]],
                Rows=results,
            )
        )
    for key in ("RosterCount", *SUMMARY_KEYS):
        require(sum(f[key] or 0 for f in aggregate["Faculties"]) == aggregate["Total" + key])
    require(aggregate["TotalGroupCount"] == 203 and aggregate["TotalGroupDisciplineCount"] == 404)
    return aggregate


def import_pdf(blob):
    try:
        reader = PdfReader(BytesIO(blob))
        require(len(reader.pages) == 93 and not reader.is_encrypted)
        result = parse_pages([page.extract_text() for page in reader.pages])
        appendix = PdfWriter()
        for i in range(39, 42):
            appendix.add_page(reader.pages[i])
        buf = BytesIO()
        appendix.write(buf)
        result["OriginalOrderAppendixPdf"] = base64.b64encode(buf.getvalue()).decode()
        return result
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError("Не удалось прочитать исторический отчёт") from exc


def render_history(data):
    """Render the shared aggregate, including its narratives and source appendices."""
    buffer = BytesIO()
    font = pdf_font()
    normal = ParagraphStyle("historical", fontName=font, fontSize=10, leading=14, spaceAfter=6)
    heading = ParagraphStyle(
        "historical heading",
        parent=normal,
        fontSize=14,
        leading=18,
        spaceBefore=12,
        keepWithNext=True,
    )
    story = []

    def add(text, style=normal):
        if text:
            story.append(Paragraph(escape(str(text)), style))

    def paragraphs(values):
        for value in values:
            add(value)

    add(data["Period"], heading)
    paragraphs(data.get("IntroductionParagraphs", []))
    add(
        f"Списочный состав — {data['TotalRosterCount']}. Групп — {data['TotalGroupCount']}. "
        f"Дисциплин в группах — {data['TotalGroupDisciplineCount']}."
    )
    add(
        f"Участие — {data['ParticipationPercent']}. Не допущены — {data['NotAdmittedPercent']}. "
        f"Не явились — {data['AbsentPercent']}."
    )
    for index in range(1, 4):
        paragraphs(data.get(f"SummaryAfterTable{index}Paragraphs", []))

    for faculty in data["Faculties"]:
        add(faculty["Name"], heading)
        add(
            f"Групп — {faculty['GroupCount']}. Списочный состав — {faculty['RosterCount']}. "
            f"Участие — {faculty['ParticipationPercent']}."
        )
        paragraphs(faculty.get("OverviewParagraphs", []))
        for table in data["AssessmentTables"]:
            if table["FacultyAbbreviation"] != faculty["Abbreviation"]:
                continue
            add(f"Таблица {table['TableNumber']} · {table['AssessmentType']}", heading)
            paragraphs(table.get("DiscussionParagraphs", []))
            for result in table["Rows"]:
                add(
                    f"{result['GroupName']} · {result['DisciplineName']}. "
                    f"Аттестация — {result['FirstResult']}, тестирование — {result['SecondResult']}. "
                    f"Прошли {result['PassedCount']} из {result['RosterCount']}, "
                    f"не допущены {result['NotAdmittedCount']}, не явились {result['AbsentCount']}."
                )

    add("Выводы", heading)
    paragraphs(data.get("ConclusionParagraphs", []))
    add("Приложение 2. Сокращения", heading)
    for entry in data.get("Abbreviations", []):
        add(f"{entry['Number']}. {entry['SourceText']}")
    for appendix in data.get("Appendices", []):
        add(f"Приложение {appendix['Number']}. {appendix['FacultyAbbreviation']}", heading)
        for group in appendix["Groups"]:
            add(f"{group['GroupName']} · {group['SourceDetails']}")
    order = data.get("OriginalOrderAppendixPdf")
    if order:
        add("Приложение 1. Приказ приведён в конце отчёта.", heading)

    SimpleDocTemplate(buffer).build(story)
    if not order:
        return buffer.getvalue()
    writer = PdfWriter()
    writer.append(PdfReader(buffer))
    writer.append(PdfReader(BytesIO(base64.b64decode(order, validate=True))))
    combined = BytesIO()
    writer.write(combined)
    return combined.getvalue()
