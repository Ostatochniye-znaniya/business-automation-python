import pytest
from starlette.requests import Request

from app.core.config import Settings, get_settings
from app.modules.users.mock_auth import (
    MOCK_PROFILES,
    extract_mock_role_candidate,
    resolve_mock_profile,
)


def _make_request(
    *,
    headers: dict[str, str] | None = None,
    query: str = "",
    cookies: dict[str, str] | None = None,
) -> Request:
    raw_headers = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    if cookies:
        cookie_header = "; ".join(f"{k}={v}" for k, v in cookies.items())
        raw_headers.append((b"cookie", cookie_header.encode()))
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/auth/me",
        "query_string": query.encode(),
        "headers": raw_headers,
    }
    return Request(scope)


def test_production_allows_mock_auth_without_sso():
    settings = Settings(
        _env_file=None,
        APP_ENV="production",
        DEMO_DATA=False,
        MOCK_AUTH_ENABLED=True,
        SHARED_SESSION_SECRET="x" * 32,
    )
    assert settings.MOCK_AUTH_ENABLED is True
    assert settings.MOCK_AUTH_DEFAULT_ROLE == "Admin"
    assert settings.MOCK_AUTH_HEADER_NAME == "X-Mock-Role"


@pytest.mark.parametrize(
    "identifier, expected_slug",
    [
        ("Admin", "admin"),
        ("mock-lpr", "lpr"),
        ("mock_hod", "hod"),
        ("Преподаватель", "teacher"),
        ("декан", "rod"),
        ("DEPARTMENT_HEAD", "rod"),
        ("CHAIR_HEAD", "hod"),
        ("DepartmentResponsible", "department_responsible"),
        ("resp", "department_responsible"),
        ("7", "student"),
        ("гость", "guest"),
    ],
)
def test_resolve_mock_profile_aliases(identifier, expected_slug):
    profile = resolve_mock_profile(identifier)
    assert profile is not None
    assert profile.role_slug == expected_slug


def test_extract_mock_role_precedence(monkeypatch):
    monkeypatch.setenv("MOCK_AUTH_HEADER_NAME", "X-Mock-Role")
    get_settings.cache_clear()
    try:
        req = _make_request(
            headers={"X-Mock-Role": "teacher", "X-Role": "lpr", "Authorization": "Bearer mock-hod"},
            query="mock_role=rod",
            cookies={"mock_role": "guest"},
        )
        assert extract_mock_role_candidate(req) == "teacher"

        req_xrole = _make_request(
            headers={"X-Role": "lpr", "Authorization": "Bearer mock-hod"},
            query="mock_role=rod",
            cookies={"mock_role": "guest"},
        )
        assert extract_mock_role_candidate(req_xrole) == "lpr"

        req_bearer = _make_request(
            headers={"Authorization": "Bearer mock-hod"},
            query="mock_role=rod",
            cookies={"mock_role": "guest"},
        )
        assert extract_mock_role_candidate(req_bearer) == "mock-hod"

        req_query = _make_request(query="mock_role=rod", cookies={"mock_role": "guest"})
        assert extract_mock_role_candidate(req_query) == "rod"

        req_cookie = _make_request(cookies={"mock_role": "guest"})
        assert extract_mock_role_candidate(req_cookie) == "guest"

        assert extract_mock_role_candidate(_make_request()) is None
    finally:
        get_settings.cache_clear()


async def test_mock_endpoints_when_disabled(client):
    roles_resp = await client.get("/api/auth/mock/roles")
    assert roles_resp.status_code == 200
    assert len(roles_resp.json()) == len(MOCK_PROFILES)

    status_resp = await client.get("/api/auth/mock/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["enabled"] is False
    assert status_resp.json()["current_active_role"] is None

    switch_resp = await client.get("/api/auth/mock/switch?role=teacher")
    assert switch_resp.status_code == 400


async def test_mock_auth_flow_with_database(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "DEMO_DATA", False)
    monkeypatch.setattr(get_settings(), "MOCK_AUTH_ENABLED", True)
    monkeypatch.setattr(get_settings(), "MOCK_AUTH_DEFAULT_ROLE", "Admin")

    # Default role without cookies/headers
    me_default = await client.get("/api/auth/me")
    assert me_default.status_code == 200
    assert me_default.json()["role"] == "ADMIN"
    assert me_default.json()["external_id"] == "mock-admin-001"

    # Header override
    me_teacher = await client.get("/api/auth/me", headers={"X-Mock-Role": "teacher"})
    assert me_teacher.status_code == 200
    assert me_teacher.json()["role"] == "TEACHER"
    assert me_teacher.json()["external_id"] == "mock-teacher-004"

    # Bearer mock-{role} override
    me_hod = await client.get("/api/auth/me", headers={"Authorization": "Bearer mock-hod"})
    assert me_hod.status_code == 200
    assert me_hod.json()["role"] == "CHAIR_HEAD"

    # Query override
    me_rod = await client.get("/api/auth/me?mock_role=rod")
    assert me_rod.status_code == 200
    assert me_rod.json()["role"] == "DEPARTMENT_HEAD"

    # Switch endpoint sets cookies
    sw = await client.get("/api/auth/mock/switch?role=lpr")
    assert sw.status_code == 200
    assert sw.json()["success"] is True
    assert sw.json()["active_role"] == "lpr"
    assert sw.json()["user"]["role"] == "LPR"

    me_after_switch = await client.get("/api/auth/me")
    assert me_after_switch.status_code == 200
    assert me_after_switch.json()["role"] == "LPR"

    # Status reflects active role
    st = await client.get("/api/auth/mock/status")
    assert st.status_code == 200
    assert st.json()["enabled"] is True
    assert st.json()["current_active_role"] == "lpr"

    # Dev-users / dev-login work for /py/login dropdown in mock mode
    dev_users = await client.get("/api/auth/dev-users")
    assert dev_users.status_code == 200
    items = dev_users.json()
    assert len(items) == 7
    teacher_item = next(u for u in items if u["role"] == "TEACHER")

    login_resp = await client.post("/api/auth/dev-login", json={"user_id": teacher_item["id"]})
    assert login_resp.status_code == 200
    assert login_resp.json()["role"] == "TEACHER"

    me_logged_in = await client.get("/api/auth/me")
    assert me_logged_in.status_code == 200
    assert me_logged_in.json()["role"] == "TEACHER"

    # Logout clears cookies and returns to default role
    logout_resp = await client.post("/api/auth/logout")
    assert logout_resp.status_code == 204
    me_reset = await client.get("/api/auth/me")
    assert me_reset.status_code == 200
    assert me_reset.json()["role"] == "ADMIN"
