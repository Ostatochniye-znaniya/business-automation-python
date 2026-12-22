import pytest

from app.modules.testing import workflow


@pytest.mark.parametrize(
    ("electronic", "paper", "required", "expected"),
    [
        ("MISSING", "MISSING", True, (False, False, False)),
        ("SUBMITTED", "MISSING", True, (False, False, False)),
        ("REJECTED", "REJECTED", True, (False, False, False)),
        ("APPROVED", "REJECTED", True, (True, False, False)),
        ("APPROVED", "APPROVED", True, (True, True, True)),
        ("APPROVED", "APPROVED", False, (True, None, True)),
        ("SUBMITTED", "NOT_REQUIRED", False, (False, None, False)),
    ],
)
async def test_report_overview_submission_flags(monkeypatch, electronic, paper, required, expected):
    row = {
        "status": "COMPLETED",
        "electronic_status": electronic,
        "paper_status": paper,
        "paper_reports_required": required,
        "electronic_comment": "Электронное замечание",
        "paper_comment": "Бумажное замечание",
    }

    async def fake_checks(db, actor, period_id):
        return [row]

    monkeypatch.setattr(workflow, "checks", fake_checks)
    result = await workflow.overview(db=None, actor=None)
    actual = result["items"][0]
    assert (
        actual["electronic_submitted"],
        actual["paper_submitted"],
        actual["all_submitted"],
    ) == expected
    assert actual["electronic_comment"] == row["electronic_comment"]
    assert actual["paper_comment"] == row["paper_comment"]
