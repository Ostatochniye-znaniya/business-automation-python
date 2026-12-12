from datetime import date

import pytest
from fastapi import HTTPException, Response

from app.core.config import Settings
from app.core.exceptions import ValidationError
from app.modules.groups.planning import course, eligible, evaluate
from app.modules.reports.documents import report_docx
from app.modules.reports.router import assessment_type, parse_grades
from app.modules.reports.storage import validate_key
from app.modules.testing.router import Delivery, manager
from app.modules.users import dependencies as identity


def test_common_session_expiry_and_signature(monkeypatch):
    monkeypatch.setattr(identity, "time", lambda: 100)
    response = Response()
    identity.create_session(response, 123)
    value = response.headers["set-cookie"].split(";")[0].split("=")[1]
    assert identity.session_user_id(value) == 123
    assert identity.session_user_id(value.replace("123.", "321.")) is None
    assert identity.session_user_id("1.9999999999.я") is None
    monkeypatch.setattr(identity, "time", lambda: 200 + identity.SESSION_SECONDS)
    assert identity.session_user_id(value) is None


def test_production_rejects_demo_and_weak_secret():
    for kwargs in (
        dict(APP_ENV="production", DEMO_DATA=True),
        dict(APP_ENV="production"),
        dict(APP_ENV="production", SHARED_SESSION_SECRET="short"),
    ):
        with pytest.raises(ValueError):
            Settings(_env_file=None, **kwargs)


def test_cohort_rotation():
    current = 2026 * 2 + 1
    window = [
        dict(id=i, pos=current + i, period="past" if i < 0 else "current" if i == 0 else "future")
        for i in range(-8, 3)
    ]
    groups = {
        i: dict(isActive=True, groupNumber=f"251-10{i}", education_level="bachelor") for i in (1, 2)
    }
    assert course("251-101", current) == 2
    assert not eligible(groups[1], current - 2)
    assert eligible(groups[1], current - 1)
    assert course("demo", current) is None
    plan, cells, allowed = evaluate(groups, window, {(1, -1): True}, {}, {}, None)
    assert allowed == {2}
    assert plan == {(2, 0): "automatic", (1, 1): "automatic", (2, 2): "automatic"}
    assert cells[1, 0]
    with pytest.raises(HTTPException):
        evaluate(groups, window, {(1, -1): True}, {(1, 0): "manual"}, {}, None)


def test_external_request_moves_assignment_rights():
    t = dict(externalFaculty=False, groupDept=1, disciplineDept=2, externalRequestSentAt=None)
    assert manager(t) == 1
    t["externalFaculty"] = True
    assert manager(t) is None
    t["externalRequestSentAt"] = date.today()
    assert manager(t) == 2


def test_file_and_link_validation():
    with pytest.raises(HTTPException):
        Delivery(isInPerson=False, lmsUrl="javascript:invalid").location()
    for key in ("../file.pdf", "/etc/passwd", "reports/../outside", "a/b%2fother"):
        with pytest.raises(ValidationError):
            validate_key(key)
    validate_key("reports/1/abcd.docx")


def test_docx_interim_results():
    data = [
        dict(
            student="Петров Пётр",
            intermediate_result=4,
            testing_result=0,
            participation_status="PASSED",
        )
    ]
    assert parse_grades(report_docx({}, data)) == {1: ("Петров Пётр", "4")}
    assert assessment_type(["4.0", "5"]) == "exam"
    assert assessment_type(["Зачёт", "4"]) == "mixed"
    with pytest.raises(HTTPException):
        parse_grades(b"invalid")


def test_historical_pdf_requires_matching_document():
    from app.modules.dashboard.historical_report import import_pdf, parse_pages

    with pytest.raises(ValidationError):
        import_pdf(b"unreadable")
    with pytest.raises(ValidationError):
        parse_pages([""] * 93)


def test_empty_compose_session_secret_uses_ephemeral_key(monkeypatch):
    monkeypatch.setenv("SHARED_SESSION_SECRET", "")
    assert Settings(_env_file=None).SHARED_SESSION_SECRET is None


async def test_shared_auth_profile_verifies_bearer_server_side(monkeypatch):
    import httpx

    from app.integrations import identity_provider as provider

    url = "https://sso.example/api/v1/users/me"
    monkeypatch.setattr(
        provider,
        "get_settings",
        lambda: Settings(
            _env_file=None,
            SHARED_AUTH_PROFILE_URL=url,
        ),
    )

    def profile(request):
        assert str(request.url) == url
        if request.headers["Authorization"] != "Bearer valid":
            return httpx.Response(401)
        return httpx.Response(
            200, json={"id": "person-A", "email": "a@example.org", "name": "Анна"}
        )

    client = httpx.AsyncClient
    monkeypatch.setattr(
        provider.httpx,
        "AsyncClient",
        lambda **kwargs: client(transport=httpx.MockTransport(profile), **kwargs),
    )
    assert (await provider.fetch_identity("valid")).id == "person-A"
    with pytest.raises(HTTPException) as error:
        await provider.fetch_identity("expired")
    assert error.value.status_code == 401


def test_s3_document_roundtrip_contract(monkeypatch):
    from io import BytesIO

    import boto3
    from botocore.response import StreamingBody
    from botocore.stub import Stubber

    from app.core.exceptions import NotFoundError
    from app.modules.reports import storage as shared_files

    client = boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
        endpoint_url="https://s3.example",
    )
    settings = Settings(_env_file=None, S3_ENDPOINT="https://s3.example")
    monkeypatch.setattr(shared_files, "get_settings", lambda: settings)
    monkeypatch.setattr(shared_files, "object_storage", lambda: client)
    key = "analytical-reports/sample.pdf"
    content = b"%PDF-"
    object_ref = {"Bucket": settings.S3_BUCKET, "Key": key}
    with Stubber(client) as service:
        service.add_response(
            "put_object", {}, {**object_ref, "Body": content, "ContentType": "application/pdf"}
        )
        service.add_response(
            "get_object", {"Body": StreamingBody(BytesIO(content), len(content))}, object_ref
        )
        service.add_response("delete_object", {}, object_ref)
        service.add_client_error("get_object", "NoSuchKey", expected_params=object_ref)
        shared_files.write_document(key, content, "application/pdf")
        assert shared_files.read_document(key) == content
        shared_files.delete_document(key)
        with pytest.raises(NotFoundError):
            shared_files.read_document(key)
        service.assert_no_pending_responses()


def test_directory_user_access_token_is_encrypted_and_bound_to_account(monkeypatch):
    from starlette.requests import Request

    from app.integrations import student_directory

    settings = Settings(
        _env_file=None,
        SHARED_SESSION_SECRET="temporary-test-key" * 3,
        SHARED_STUDENT_DIRECTORY_URL="https://identity.example/api/v1/mplk/students",
    )
    monkeypatch.setattr(student_directory, "get_settings", lambda: settings)
    response = Response()
    student_directory.bind_directory_token(response, 8, "visible-only-to-the-directory")
    header = response.headers["set-cookie"]
    assert "visible-only-to-the-directory" not in header
    cookie = header.split(";", 1)[0].encode()
    request = Request({"type": "http", "headers": [(b"cookie", cookie)]})
    assert student_directory.directory_token(request, 8) == "visible-only-to-the-directory"
    with pytest.raises(HTTPException) as error:
        student_directory.directory_token(request, 9)
    assert error.value.status_code == 401


async def test_fetch_student_directory_for_one_group(monkeypatch):
    import httpx
    from starlette.requests import Request

    from app.integrations import student_directory

    endpoint = "https://identity.example/api/v1/mplk/students"
    settings = Settings(
        _env_file=None, SHARED_STUDENT_DIRECTORY_URL=endpoint, SHARED_SESSION_SECRET="s" * 32
    )
    monkeypatch.setattr(student_directory, "get_settings", lambda: settings)

    def serve(request):
        assert request.url.params["group"] == "251-101"
        assert request.headers["Authorization"] == "Bearer authorized"
        return httpx.Response(
            200,
            json={
                "data": {"students": [{"lastName": "Иванова", "firstName": "Анна"}, "Петров Пётр"]}
            },
        )

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        student_directory.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(serve), **kwargs),
    )
    request = Request({"type": "http", "headers": [(b"authorization", b"Bearer authorized")]})
    assert await student_directory.fetch_roster(request, 8, "251-101") == {
        1: "Иванова Анна",
        2: "Петров Пётр",
    }
