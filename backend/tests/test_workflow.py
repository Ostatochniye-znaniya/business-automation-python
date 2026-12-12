"""Integration tests against a local MySQL snapshot. Every test rolls back its changes."""

import os
from datetime import date, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import get_settings
from app.db.demo import seed_demo_data
from app.db.dependencies import get_db_session
from app.db.schema import verify_schema
from app.modules.users.dependencies import ROLE_NAMES


class Workflow:
    def __init__(self, client):
        self.client = client

    async def call(self, path, method="GET", status=200, **kwargs):
        response = await self.client.request(method, "api" + path, **kwargs)
        assert response.status_code == status, (path, response.text[:500])
        if response.content and "application/json" in response.headers.get("content-type", ""):
            return response.json()
        return response

    async def login(self, role):
        return (await self.call("/auth/dev-login?role=" + role, "POST"))["user"]


@pytest.fixture
async def api(application, tmp_path, monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run the MySQL workflow tests")
    if make_url(url).database != "knowledge_verification":
        raise ValueError("Use the disposable knowledge_verification database")
    monkeypatch.setenv("DEMO_DATA", "true")
    monkeypatch.setenv("REPORT_STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            await conn.begin()
            await verify_schema(conn)

            async def session():
                async with AsyncSession(
                    conn, join_transaction_mode="create_savepoint", expire_on_commit=False
                ) as db:
                    yield db

            async for db in session():
                async with db.begin():
                    await seed_demo_data(db)
                    await seed_demo_data(db)
            application.dependency_overrides[get_db_session] = session
            transport = ASGITransport(app=application, root_path="/py")
            async with AsyncClient(transport=transport, base_url="http://testserver/py/") as client:
                yield Workflow(client)
            await conn.rollback()
    finally:
        application.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.parametrize("role", ROLE_NAMES)
async def test_demo_roles_and_logout(api, role):
    available = await api.call("/auth/dev-users")
    assert {u["role_slug"] for u in available["available_roles"]} == set(ROLE_NAMES)
    actor = await api.login(role)
    assert actor["roleSlug"] == role
    assert await api.call("/users/me") == actor
    await api.call("/auth/logout", "POST", 204)
    await api.call("/users/me", status=401)


@pytest.mark.parametrize(
    "path",
    [
        "/users",
        "/users/export",
        "/admin/teaching-directory",
        "/admin/access-requests",
        "/admin/processes",
        "/admin/settings",
        "/admin/tech-logs",
        "/admin/audit-logs",
        "/orders",
        "/planning",
        "/dashboard",
        "/testing",
        "/reports",
        "/statistics/filters",
        "/imports",
    ],
)
async def test_read_permissions(api, path):
    await api.call(path, status=401)
    await api.login("teacher")
    await api.call(path, status=403)
    await api.login("admin")
    if path == "/testing":
        await api.login("hod")
    await api.call(path, status=204 if path == "/planning" else 200)


@pytest.mark.parametrize(
    "name,data",
    [
        ("faculties", {"facultyName": "Факультет"}),
        ("departments", {"name": "Новая кафедра"}),
        ("disciplines", {"name": "Новый курс"}),
        ("semesters", {"semesterYear": 2098, "semesterPart": 2, "yearPart": 1}),
        ("programs", {"name": "Новая программа"}),
        ("statuses", {"statusName": "Тестовый статус"}),
        ("roles", {"roleName": "Тестовая роль"}),
    ],
)
async def test_catalog_crud(api, name, data):
    await api.login("admin")
    path = "/" + name
    created = await api.call(path, "POST", 201, json=data)
    item = f"{path}/{created['id']}"
    assert (await api.call(item))["id"] == created["id"]
    await api.call(item, "PUT", json=data)
    await api.login("teacher")
    await api.call(item, "DELETE", 403)
    await api.login("admin")
    await api.call(item, "DELETE")
    await api.call(item, status=404)


async def test_references_and_teaching_directory(api):
    await api.login("lpr")
    directory = await api.call("/admin/teaching-directory")
    program = directory["programs"][0]["id"]
    discipline = directory["disciplines"][0]["id"]
    ids = [row["disciplineId"] for row in directory["curriculum"] if row["programId"] == program]
    route = f"/admin/teaching-directory/programs/{program}"
    await api.call(route, "PUT", json={"ids": ids})
    await api.call(route, "PUT", 422, json={"ids": [2147483647]})
    await api.call(f"/programs/{program}", "DELETE", 409)
    await api.call(f"/disciplines/{discipline}", "DELETE", 409)
    groups = await api.call("/groups")
    await api.call(f"/groups/{groups[0]['id']}", "DELETE", 409)
    await api.call(
        "/groups", "POST", 404, json={"groupNumber": "001-123", "studyProgramId": 2147483647}
    )


async def test_sso_access_requests(api, monkeypatch):
    from unittest.mock import AsyncMock

    from app.integrations.identity_provider import IdentityProfile

    profile = IdentityProfile(
        id="contract-test-employee",
        email="parity-employee@example.invalid",
        name="Пётр",
        surname="Иванов",
    )
    provider = AsyncMock(return_value=profile)
    monkeypatch.setattr("app.modules.users.auth_router.fetch_identity", provider)

    async def callback(status=200):
        return await api.call("/auth/callback", "POST", status, json={"access": "test"})

    user = (await callback())["user"]
    assert user["roleSlug"] == "guest"
    assert (await callback())["user"]["id"] == user["id"]
    role = next(r for r in await api.call("/roles") if r["roleName"] == "Преподаватель")
    await api.call("/access-requests", "POST", json={"roleId": role["id"]})
    await api.call("/admin/access-requests", status=403)
    await api.login("admin")
    pending = await api.call("/admin/access-requests")
    rid = next(r["id"] for r in pending["items"] if r["userId"] == user["id"])
    path = f"/admin/access-requests/{rid}/decision"
    await api.call(path, "POST", 422, json={"approved": False})
    await api.call(path, "POST", json={"approved": True})
    await api.call(path, "POST", 409, json={"approved": True})
    assert (await callback())["user"]["roleSlug"] == "teacher"
    provider.return_value = profile.model_copy(update={"id": "other-sub"})
    await callback(409)


async def test_import_preserves_roles_and_is_atomic(api):
    await api.login("admin")

    async def send(lines, status=200):
        return await api.call(
            "/imports/employees",
            "POST",
            status,
            files={
                "file": ("staff.csv", ("external_id,full_name,department_id\n" + lines).encode())
            },
        )

    await send("py-demo-teacher,Новое имя,\nmissing,Тест,1234567\n", 422)
    before = await api.login("teacher")
    assert before["full_name"] != "Новое имя"
    await api.login("admin")
    assert (await send("py-demo-teacher,Новое имя,\n"))["records_processed"] == 1
    teacher = await api.login("teacher")
    assert teacher["full_name"] == "Новое имя" and teacher["roleSlug"] == "teacher"
    for key in ("email", "department_id", "faculty_id"):
        assert teacher[key] == before[key] and teacher[key]


@pytest.fixture
async def planned(api):
    await api.login("lpr")
    p = await api.call("/planning/autofill", "POST")
    sid = p["currentSemesterId"]
    gid = p["studyPrograms"][0]["groups"][0]["groupId"]
    change = dict(
        currentSemesterId=sid,
        version=p["version"],
        changes=[dict(groupId=gid, semesterId=sid, planned=True)],
    )
    p = await api.call("/planning", "PATCH", json=change)
    await api.call("/planning", "PATCH", 409, json=change)
    await api.login("hod")
    choice = (await api.call("/department/groups"))["choices"][0]
    await api.call(
        "/department/groups",
        "PATCH",
        json=dict(
            version=p["version"],
            currentSemesterId=sid,
            decisions=[
                dict(
                    studyProgramId=choice["studyProgramId"],
                    course=choice["course"],
                    selectedGroupId=gid,
                )
            ],
        ),
    )
    disciplines = await api.call(f"/disciplines/available/{gid}")
    await api.call(
        f"/disciplines/selection/{gid}",
        "PUT",
        json=dict(semesterId=sid, disciplineIds=[d["id"] for d in disciplines[:2]]),
    )
    items = await api.call("/testing")
    assert len(items) == 2
    day = date.today()
    for item in items:
        tid = item["testingId"]
        uid = (await api.call(f"/testing/{tid}/available-teachers"))[0]["teacherId"]
        data = dict(periodStart=str(day), periodEnd=str(day + timedelta(days=5)), teacherIds=[uid])
        await api.call(f"/testing/{tid}/teacher-assignments", "PUT", json=data)
    return items


@pytest.fixture
async def approved(api, planned):
    await api.login("teacher")
    tasks = await api.call("/teacher/testing")
    assert len(tasks) == 2
    for i, task in enumerate(tasks):
        base = f"/teacher/testing/{task['testingId']}"
        await api.call(base + "/delivery", "PUT", json=dict(isInPerson=True, room="123"))
        slot = dict(date=str(date.today()), pairNumber=1)
        if i:
            await api.call(base + "/choose-time", "PUT", 409, json=slot)
            slot["pairNumber"] = 2
        await api.call(base + "/choose-time", "PUT", json=slot)
        assert (await api.call(base + "/approve", "POST"))["approvalStatus"] == "approved"
        await api.call(base + "/approve", "POST", 409)
    return await api.call("/teacher/testing")


async def test_stale_roster_and_invalid_rows(api, approved):
    path = f"/results/{approved[0]['testingId']}/statement"
    statement = await api.call(path)
    assert statement["editable"]
    await api.call(path, "PUT", 409, json=dict(statement, roster_version="0" * 64))
    await api.call(path, "PUT", 422, json=statement)
    assert await api.call(path) == statement
    await api.login("student")
    await api.call(path, status=403)
    assert await api.call("/students/schedule")


async def test_report_and_closure_lifecycle(api, approved):
    sid = approved[0]["semesterId"]
    close = f"/semesters/{sid}/close"
    await api.call(close, "POST", 403)
    await api.login("lpr")
    await api.call(close, "POST", 409)
    for task in approved:
        await api.login("teacher")
        path = f"/results/{task['testingId']}/statement"
        statement = await api.call(path)
        for i, row in enumerate(statement["rows"]):
            row.update(intermediate_result=4, testing_result=i)
        statement["rows"][-1].update(participation_status="ABSENT", testing_result=None)
        await api.call(path, "PUT", 204, json=dict(statement, complete=True))
        saved = await api.call(path)
        assert float(saved["rows"][0]["testing_result"]) == 0
        assert saved["rows"][-1]["participation_status"] == "ABSENT"
        report = next(
            a for a in await api.call("/teacher/reports") if a["reportId"] == task["reportId"]
        )
        rid = report["reportId"]
        params = {k: report[k] for k in ("groupId", "disciplineId", "semesterId")}
        doc = await api.call("/teacher/reports/generate", params=params)
        assert doc.content.startswith(b"PK")
        route = f"/teacher/reports/{rid}/upload"
        upload = dict(file=("a.docx", doc.content))
        item = await api.call(route, "POST", files=upload)
        assert not (await api.call(path))["editable"]
        await api.login("lpr")
        assert (
            await api.call(f"/reports/download/{rid}?fileVersion=" + item["fileVersion"])
        ).content == doc.content
        review = f"/reports/{rid}/review"
        await api.call(
            review, "PUT", 409, json=dict(kind="electronic", approved=True, version="0" * 64)
        )
        await api.call(
            review, "PUT", json=dict(kind="electronic", approved=True, version=item["fileVersion"])
        )
        await api.call(review, "PUT", json=dict(kind="paper", approved=True))
        assert len(await api.call(f"/reports/{rid}/history")) == 2
        await api.login("teacher")
        await api.call(route, "POST", 409, files=upload)
    await api.login("lpr")
    assert (await api.call(close, "POST"))["closed"]
    await api.call(close, "POST", 409)
    await api.call(review, "PUT", 409, json=dict(kind="paper", approved=False))


async def test_schedule_preview_and_concurrent_review(api, approved):
    await api.login("rod")
    pdf = await api.call("/schedules/pdf")
    assert pdf.content.startswith(b"%PDF")

    async def upload():
        return (
            await api.call(
                "/schedules",
                "POST",
                data=dict(semesterId=approved[0]["semesterId"]),
                files=dict(file=("schedule.pdf", pdf.content)),
            )
        )["id"]

    did = await upload()

    async def preview():
        response = await api.call(f"/schedules/{did}/preview")
        assert response.content == pdf.content
        return response.headers["X-Document-Version"]

    version = await preview()
    await upload()
    path = f"/schedules/{did}/review"
    await api.call(path, "PUT", 409, json=dict(version=version, approved=True))
    await api.call(path, "PUT", 204, json=dict(version=await preview(), approved=True))


async def test_planning_export_history_and_filters(api, planned):
    await api.login("lpr")
    current = await api.call("/planning")
    sid = current["currentSemesterId"]
    program = current["studyPrograms"][0]
    group = program["groups"][0]
    export = await api.call(f"/recommendations/export?period_id={sid}")
    assert group["groupNumber"] in export.content.decode("utf-8-sig")
    assert await api.call(f"/recommendations/history?period_id={sid}")
    assert not (await api.call("/planning?facultyId=2147483647"))["studyPrograms"]
    await api.login("teacher")
    await api.call(f"/recommendations/export?period_id={sid}", status=403)


async def test_disagreeing_upload_and_withdrawal(api, approved):
    item = (await api.call("/teacher/reports"))[0]
    params = {k: item[k] for k in ("groupId", "disciplineId", "semesterId")}
    pdf = await api.call("/teacher/reports/generate", params=dict(params, format="pdf"))
    assert pdf.content.startswith(b"%PDF")
    rid = item["reportId"]
    path = f"/reports/upload/{rid}"
    await api.call(path, "POST", 415, files={"file": ("a.pdf", pdf.content, "text/html")})
    await api.call(path, "POST", 422, files={"file": ("a.pdf", b"invalid", "application/pdf")})
    data = dict(file=("../отчёт.pdf", pdf.content, "application/pdf"))
    for _ in range(3):
        uploaded = await api.call(path, "POST", files=data)
        assert uploaded["fileName"] == "отчёт.pdf"
        withdraw = f"/teacher/reports/{rid}/withdraw?version="
        await api.call(withdraw + "stale", "POST", 409)
        await api.call(withdraw + uploaded["fileVersion"], "POST", 204)
    await api.call(path, "POST", 409, files=data)


async def test_summary_export_participation(api, approved):
    tid = approved[0]["testingId"]
    sid = approved[0]["semesterId"]
    path = f"/results/{tid}/statement"
    statement = await api.call(path)
    for i, row in enumerate(statement["rows"]):
        row.update(intermediate_result=4, testing_result=i)
    statement["rows"][2].update(participation_status="ABSENT", testing_result=None)
    await api.call(path, "PUT", 204, json=dict(statement, complete=True))
    await api.login("lpr")
    csv = await api.call(f"/exports/summary/{sid}.csv")
    assert ";3;2;1;0;" in csv.content.decode("utf-8-sig")
    assert ";3;66.67;True" in csv.content.decode("utf-8-sig")
    summary = await api.call(f"/semesters/{sid}/closure-summary")
    assert summary["results_pending"] == 1 and summary["total_checks"] == 2
    assert summary["electronic_pending"] == 2 and summary["paper_pending"] == 2


async def test_order_draft_publication_and_policy(api, approved):
    from app.modules.orders.router import Order

    sid = approved[0]["semesterId"]
    await api.login("lpr")
    today = date.today().isoformat()
    order = {field.alias: today for field in Order.model_fields.values()}
    order.update(
        semesterId=sid, requiresPaperReports=True, status="draft", paperReportDeadline=None
    )
    await api.call("/orders", "POST", 422, json=order)
    order["requiresPaperReports"] = False
    draft = await api.call("/orders", "POST", json=order)
    oid = draft["id"]
    issued = await api.call(f"/orders/sign/{oid}", "POST")
    assert issued["status"] == "issued" and issued["number"]
    assert (await api.call(f"/orders/sign/{oid}", "POST"))["number"] == issued["number"]
    assert (await api.call(f"/orders/download/{oid}")).content.startswith(b"%PDF")
    assert not (await api.call(f"/semesters/{sid}/closure-summary"))["paper_reports_required"]
    await api.login("teacher")
    item = (await api.call("/teacher/reports"))[0]
    report = item["reportId"]
    doc = await api.call(
        "/teacher/reports/generate",
        params={k: item[k] for k in ("groupId", "disciplineId", "semesterId")},
    )
    upload = await api.call(
        f"/teacher/reports/{report}/upload", "POST", files={"file": ("form.docx", doc.content)}
    )
    await api.login("rod")
    review = f"/reports/{report}/review"
    result = await api.call(
        review, "PUT", json=dict(kind="electronic", approved=True, version=upload["fileVersion"])
    )
    assert result["allDone"] and result["paperStatus"] == "not_required"
    await api.call(review, "PUT", 409, json=dict(kind="paper", approved=True))


async def test_role_changes_and_audit(api):
    teacher = await api.login("teacher")
    actor = await api.login("admin")
    role = next(r for r in await api.call("/roles") if r["roleName"] == "Гость")
    await api.call("/users/roles", "POST", 409, json={"userId": actor["id"], "roleIds": []})
    await api.call(
        "/users/roles",
        "POST",
        json={"userId": teacher["id"], "roleIds": [role["id"]], "reason": "Тест"},
    )
    path = f"/admin/users/{teacher['id']}/role-history"
    assert (await api.call(path))[0]["reason"] == "Тест"
    logs = await api.call("/admin/audit-logs?action=user.roles&pageSize=1")
    assert logs["items"][0]["userId"] == actor["id"]
    await api.call("/admin/audit-logs?dateFrom=2025-11-01&dateTo=2025-10-01", status=422)
    await api.login("teacher")
    await api.call(path, status=403)


async def test_user_directory_scope_and_role_changes(api):
    teacher = await api.login("teacher")
    await api.login("lpr")
    public = await api.call("/users?pageSize=1")
    assert len(public["items"]) == 1
    assert not {"status", "lastLoginAt", "statusLabel"} & public["items"][0].keys()
    assert not (await api.call("/users/filters"))["statuses"]
    roles = await api.call("/roles")
    payload = {
        "userId": teacher["id"],
        "roleIds": [
            r["id"] for r in roles if r["roleName"] in ("Преподаватель", "Заведующий кафедрой")
        ],
    }
    await api.call("/users/roles", "POST", 403, json=payload)
    await api.call("/admin/users", "POST", 403, json={"name": "Test", "email": "a@example.invalid"})
    csv = await api.call("/users/export?pageSize=1")
    assert len(csv.content.decode("utf-8-sig").splitlines()) == public["total"] + 1
    await api.login("admin")
    assert (await api.call("/users/filters"))["statuses"]
    await api.call("/users/roles", "POST", json=payload)
    record = (await api.call("/users?search=teacher@example.invalid"))["items"][0]
    assert len(record["roles"]) == 2 and "lastLoginAt" in record
    assert set((await api.login("teacher"))["roleSlugs"]) == {"teacher", "hod"}
