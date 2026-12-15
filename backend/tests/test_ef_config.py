from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.integrations import student_directory
from app.modules.periods import service as catalog
from app.modules.reports import storage
from app.modules.users import identity
from app.modules.users.auth_router import public_user


def production(**env):
    params = dict(
        APP_ENV="production",
        DEMO_DATA=False,
        SHARED_SESSION_SECRET="x" * 32,
        AUTH_BASE="https://login.example.org",
        SERVICE_NAME="testing",
        SHARED_AUTH_PROFILE_URL="https://login.example.org/me",
    )
    return Settings(_env_file=None, **(params | env))


@pytest.mark.parametrize(
    "env",
    [
        dict(DEMO_DATA=True),
        dict(SHARED_SESSION_SECRET="bad"),
        dict(AUTH_BASE="http://login.example.org"),
        dict(SERVICE_NAME=""),
    ],
)
def test_invalid_shared_config(env):
    with pytest.raises(ValidationError):
        production(**env)


def test_role_and_session(monkeypatch):
    cfg = production()
    monkeypatch.setattr(identity, "get_settings", lambda: cfg)
    from http.cookies import SimpleCookie

    from fastapi import Response

    res = Response()
    identity.create_session(res, 42)
    cookie = SimpleCookie(res.headers["set-cookie"])[identity.COOKIE]
    assert cookie["secure"] and cookie["httponly"] and cookie["path"] == "/py"
    assert identity.session_user_id(cookie.value) == 42
    assert identity.session_user_id("5." + cookie.value.split(".", 1)[1]) is None
    dean = SimpleNamespace(
        id=42,
        external_id="42",
        full_name="Dean",
        email=None,
        roleSlugs=["rod"],
        faculty_id=10,
        department_id=2,
    )
    assert public_user(dean)["department_id"] == 10
    assert public_user(dean)["role"] == "DEPARTMENT_HEAD"


def test_student_directory():
    assert student_directory.parse_roster(
        {"result": {"students": [{"surname": "Иванов", "name": "Иван"}]}}
    ) == {1: "Иванов Иван"}


async def test_calendar_normalizes_dates_from_saved_period_settings(monkeypatch):
    monkeypatch.setattr(catalog, "semester_position", lambda: 4053)
    monkeypatch.setattr(
        catalog,
        "rows",
        AsyncMock(
            return_value=[
                {"id": 9, "semester_year": 2026, "semester_part": 2, "closed": 0, "paper": None}
            ]
        ),
    )
    snapshots = AsyncMock(return_value={})
    monkeypatch.setattr(catalog, "latest", snapshots)

    before = (await catalog.calendar(None))[9]
    snapshots.return_value = {9: {**before, "start_date": "2026-09-10", "end_date": "2027-01-20"}}
    after = (await catalog.calendar(None))[9]

    assert before["start_date"] == date(2026, 9, 1)
    assert after["start_date"] == date(2026, 9, 10)
    assert after["end_date"] == date(2027, 1, 20)
    assert f"{after['end_date']:%d.%m.%Y}" == "20.01.2027"


def test_storage(monkeypatch, tmp_path):
    cfg = production(REPORT_STORAGE_DIR=str(tmp_path))
    monkeypatch.setattr(storage, "get_settings", lambda: cfg)
    key = "reports/42/document.pdf"
    storage.write_document(key, b"pdf", "application/pdf")
    assert storage.read_document(key) == b"pdf"
    storage.delete_document(key)
    assert not (tmp_path / key).exists()
    cfg.S3_ENDPOINT = "http://minio:9000"
    from io import BytesIO
    from unittest.mock import Mock

    client = Mock()
    monkeypatch.setattr(storage, "object_storage", lambda: client)
    client.get_object.return_value = {"Body": BytesIO(b"pdf")}
    storage.write_document(key, b"pdf", "application/pdf")
    client.put_object.assert_called_once_with(
        Bucket=cfg.S3_BUCKET, Key=key, Body=b"pdf", ContentType="application/pdf"
    )
    assert storage.read_document(key) == b"pdf"
    storage.delete_document(key)
    client.delete_object.assert_called_once_with(Bucket=cfg.S3_BUCKET, Key=key)
