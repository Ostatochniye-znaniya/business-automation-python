from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.ef import identity
from app.ef.auth import public_user
from app.integrations import student_directory
from app.modules.reports import storage


def production(**env):
    params = dict(
        APP_ENV="production",
        DATABASE_LAYOUT="ef",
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
