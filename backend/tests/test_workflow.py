import io
from datetime import date, timedelta

import pytest
from pypdf import PdfReader


@pytest.mark.parametrize(
    "number, issued_date", [("42-ОД", None), (None, "2026-09-01"), ("  ", None)]
)
async def test_partial_order_stays_draft(client, workflow, number, issued_date):
    response = await client.post(
        "/api/orders",
        json={
            "title": "Проверка",
            "year": "2026/2027",
            "semester": "Осень",
            "period_id": 1,
            "number": number,
            "date": issued_date,
        },
    )
    assert response.status_code == 200, response.text
    row = (await client.get("/api/orders")).json()["items"][0]
    assert row["draft"] and row["date"] == issued_date
    assert row["number"] == ((number or "").strip() or None)


async def test_order_publication_and_lpr_edits(client, workflow):
    payload = {
        "title": "О проведении проверки",
        "number": "42-ОД",
        "year": "2026/2027",
        "semester": "Осень",
        "date": date.today().isoformat(),
        "draft": True,
        "period_id": 1,
    }
    period = next(
        p for p in (await client.get("/api/periods")).json()["items"] if p["status"] == "OPEN"
    )
    payload.update(
        period_id=period["id"],
        year=period["academic_year"],
        semester="Осень" if period["semester"] == 1 else "Весна",
    )
    order = await client.post("/api/orders", json=payload)
    assert order.status_code == 200, order.text
    identifier = order.json()["id"]
    assert (await client.get(f"/api/orders/{identifier}/file")).status_code == 404
    assert (
        await client.put(f"/api/orders/{identifier}", json={**payload, "draft": False})
    ).status_code == 422
    payload["details"] = {
        "bossControl": "Иванов Иван Иванович",
        "bossMethod": "Петров Пётр Петрович",
        **{
            key: date.today().isoformat()
            for key in [
                "seminarDate",
                "eventsStartDate",
                "eventsEndDate",
                "checkSummaryDate",
                "surveySummaryDate",
                "electronicReportDeadline",
                "paperReportDeadline",
                "testingStartDate",
                "testingEndDate",
                "surveyStartDate",
                "surveyEndDate",
                "preparationStartDate",
                "preparationEndDate",
                "resultsProcessingStartDate",
            ]
        },
    }
    assert (
        await client.put(f"/api/orders/{identifier}", json={**payload, "draft": False})
    ).status_code == 200
    assert (await client.delete(f"/api/orders/{identifier}")).status_code == 409
    document = await client.get(f"/api/orders/{identifier}/file")
    assert document.status_code == 200, document.text
    assert document.content.startswith(b"%PDF")
    assert (await client.put(f"/api/orders/{identifier}", json=payload)).status_code == 409
    assert any(row["id"] == identifier for row in (await client.get("/api/orders")).json()["items"])

    path = f"/api/orders/{identifier}"
    edit = {**payload, "draft": False, "number": "43-ОД"}
    assert (await client.put(path, json=edit)).status_code == 403
    workflow["actor"] = workflow["lpr"]
    assert (await client.put(path, json={**edit, "date": None})).status_code == 409
    assert (await client.put(path, json={**edit, "details": {}})).status_code == 422
    incomplete = {**edit["details"]}
    del incomplete["seminarDate"]
    assert (await client.put(path, json={**edit, "details": incomplete})).status_code == 422
    for number in ("43-ОД", "44-ОД"):
        response = await client.put(path, json={**edit, "number": number})
        assert response.status_code == 200, response.text
        assert response.json()["number"] == number
        assert "__issued" not in response.json()["details"]
    pdf = PdfReader(io.BytesIO((await client.get(f"{path}/file")).content))
    assert "42-ОД" in pdf.pages[0].extract_text()
    assert "семинар" in pdf.pages[1].extract_text()
    assert len(pdf.pages) == 3


def test_order_date_validation_and_paper_policy():
    from app.core.exceptions import ValidationError
    from app.modules.orders.schemas import OrderCreate
    from app.modules.orders.service import validate_publication

    period = dict(academic_year="2026/2027", semester=1, paper_reports_required=True)
    details = {
        "bossControl": "Иванов",
        "bossMethod": "Петров",
        **{
            key: date.today().isoformat()
            for key in [
                "seminarDate",
                "eventsStartDate",
                "eventsEndDate",
                "checkSummaryDate",
                "surveySummaryDate",
                "electronicReportDeadline",
                "testingStartDate",
                "testingEndDate",
                "surveyStartDate",
                "surveyEndDate",
                "preparationStartDate",
                "preparationEndDate",
                "resultsProcessingStartDate",
            ]
        },
    }
    data = OrderCreate(
        title="Проверка",
        number="43-ОД",
        year=period["academic_year"],
        semester="Осень",
        date=date.today(),
        period_id=1,
        draft=False,
        details=details,
    )
    with pytest.raises(ValidationError, match="бумажных"):
        validate_publication(data, period)
    period["paper_reports_required"] = False
    validate_publication(data, period)
    data.details["eventsStartDate"] = (date.today() - timedelta(days=1)).isoformat()
    data.details["testingEndDate"] = (date.today() - timedelta(days=1)).isoformat()
    with pytest.raises(ValidationError, match="последовательность"):
        validate_publication(data, period)
