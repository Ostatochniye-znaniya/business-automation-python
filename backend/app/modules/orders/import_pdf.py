"""Extract editable order fields from text-based university order PDFs."""

import io
import re
from datetime import date

from fastapi import HTTPException
from pypdf import PdfReader

MONTHS = {
    name: index
    for index, name in enumerate(
        ("января", "февраля", "марта", "апреля", "мая", "июня",
         "июля", "августа", "сентября", "октября", "ноября", "декабря"), 1
    )
}
DATE_PATTERN = (
    r"(?<!\d)(?:\d{1,2}\.\d{1,2}\.\d{4}|"
    r"\d{1,2}\s+(?:" + "|".join(MONTHS) + r")\s+\d{4})(?!\d)"
)
RANGE_RE = re.compile(r"\bс\s+(" + DATE_PATTERN + r")\s*(?:г\.?\s*)?по\s+(" + DATE_PATTERN + ")", re.I)
NUMBER_RE = r"\d{1,12}\s*[-–—]\s*ОД"


def parse_date(value):
    value = value.lower().strip()
    try:
        if "." in value:
            day, month, year = map(int, value.split("."))
        else:
            day, month_name, year = value.split()
            day, month, year = int(day), MONTHS[month_name], int(year)
        return date(year, month, day).isoformat()
    except (ValueError, KeyError):
        return None


def extract_order(blob: bytes, filename: str = "") -> dict:
    try:
        reader = PdfReader(io.BytesIO(blob), strict=False)
        if reader.is_encrypted or len(reader.pages) > 50:
            raise ValueError("Unsupported PDF")
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:
        raise HTTPException(422, "Не удалось прочитать PDF") from exc
    if not pages or not any(page.strip() for page in pages):
        return {"details": {}, "warning": "В PDF нет текстового слоя. Заполните поля вручную."}
    first = pages[0]
    text = "\n".join(pages).replace("\u00a0", " ")
    flat = re.sub(r"\s+", " ", text)
    result = {"details": {}}
    details = result["details"]
    # Prefer isolated registration marks and explicit order headings over references.
    number = re.search(r"(?im)^\s*(" + NUMBER_RE + r")\s*$", first)
    if not number:
        number = re.search(r"(?i)приказ\s*(?:№\s*)?(" + NUMBER_RE + ")", first)
    if not number:
        number = re.search(NUMBER_RE, filename, re.I)
    if number:
        value = number.group(1) if number.lastindex else number.group()
        result["number"] = re.sub(r"\s*[-–—]\s*", "-", value).upper()
    dates = re.findall(r"(?im)^\s*(" + DATE_PATTERN + r")\s*$", first)
    if dates:
        result["date"] = parse_date(dates[-1])
    else:
        match = re.search(r"(?i)приказ\s*(?:№\s*)?" + NUMBER_RE + r"\s*от\s*(" + DATE_PATTERN + ")", first)
        if not match:
            match = re.search(r"(?i)(" + DATE_PATTERN + r")\s*№\s*" + NUMBER_RE, first)
        if not match:
            match = re.search(r"(?i)от\s*(" + DATE_PATTERN + ")", filename)
        if match:
            result["date"] = parse_date(match.group(1))
    title = re.search(r"(?i)О проведении проверки\s+остаточных знаний обучающихся", flat)
    if title:
        result["title"] = "О проведении проверки остаточных знаний обучающихся"
    overall = RANGE_RE.search(flat)
    if overall:
        details["eventsStartDate"] = parse_date(overall.group(1))
        details["eventsEndDate"] = parse_date(overall.group(2))
    stages = (
        (r"1\s*этап", "preparation"),
        (r"2\s*этап", "testing"),
        (r"3\s*этап", "resultsProcessing"),
    )
    for marker, prefix in stages:
        for match in re.finditer(marker, flat, re.I):
            span = RANGE_RE.search(flat[match.end():match.end() + 220])
            if span:
                details[prefix + "StartDate"] = parse_date(span.group(1))
                if prefix != "resultsProcessing":
                    details[prefix + "EndDate"] = parse_date(span.group(2))
                else:
                    details["checkSummaryDate"] = parse_date(span.group(2))
                break
    for pattern, key in (
        (r"представить отч[её]ты[^.]{0,100}?в срок до\s*(" + DATE_PATTERN + ")", "electronicReportDeadline"),
        (r"онлайн[–—-]семинар[^\d]{0,180}?(" + DATE_PATTERN + ")", "seminarDate"),
    ):
        match = re.search(pattern, flat, re.I)
        if match:
            details[key] = parse_date(match.group(1))
    # Only populate names when the corresponding position is explicitly present.
    initials = r"[А-ЯЁ]\.[А-ЯЁ]\.\s*[А-ЯЁ][а-яё]+"
    for position, key in (
        ("начальник[ау]? отдела контроля образовательного процесса", "bossControl"),
        ("начальник[ау]? центра по учебно-методической работе", "bossMethod"),
    ):
        match = re.search(position + r"\s+(" + initials + ")", flat, re.I)
        if match:
            details[key] = match.group(1)
    result["details"] = {key: value for key, value in details.items() if value}
    return result
