"""Atomicity and validation of the whole statement before SQL writes."""

import pytest

from app.modules.results.service import InvalidStatementError, validate_statement


def row(student_id=1, score=0, status="PASSED"):
    return dict(student_id=student_id, testing_result=score, participation_status=status)


@pytest.mark.parametrize(
    "bad_rows",
    [
        [],
        [row(2)],
        [row(), row()],
        [row(score=None)],
        [row(score=float("inf"))],
        [row(score=1e42)],
        [row(status="ABSENT")],
        [row(status="NOT_ADMITTED")],
        [row(status="OTHER")],
        [dict(student_id=1)],
        [row(0)],
    ],
)
def test_invalid_statement(bad_rows):
    with pytest.raises(InvalidStatementError) as err:
        validate_statement(bad_rows, {1})
    assert err.value.errors


def test_zero_score_and_absences():
    rows = validate_statement(
        [row(), row(2, None, "ABSENT"), row(3, None, "NOT_ADMITTED")], {1, 2, 3}
    )
    assert [r.testing_result for r in rows] == [0, None, None]
