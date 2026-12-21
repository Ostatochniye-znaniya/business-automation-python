"""Write checks for a disposable standalone stack. Run inside its backend container."""

import os

import httpx

if (
    os.environ.get("APP_ENV") not in {"development", "test"}
    or os.environ.get("DEMO_DATA") != "true"
    or os.environ.get("ALLOW_FIXTURE_WRITES") != "yes"
):
    raise SystemExit("Use only with a fresh disposable demo fixture")
base = "http://127.0.0.1:46119" if os.environ["APP_ENV"] == "test" else "http://frontend:3000"
c = httpx.Client(base_url=f"{base}/py/api/", timeout=30)


def call(path, method="GET", **kwargs):
    r = c.request(method, path, **kwargs)
    assert r.is_success, (path, r.status_code, r.text[:300])
    if not r.content:
        return
    return r.json() if "application/json" in r.headers["content-type"] else r.content


users = call("auth/dev-users")


def login(role):
    return call(
        "auth/dev-login",
        "POST",
        json=dict(user_id=next(x["id"] for x in users if x["role"] == role)),
    )


login("ADMIN")
s = next(x for x in call("periods")["items"] if x["status"] == "OPEN")
sid = s["id"]
order = dict(
    title="Тест",
    date=s["start_date"],
    year=s["academic_year"],
    semester="Осень" if s["semester"] == 1 else "Весна",
    draft=True,
    period_id=sid,
)
oid = call("orders", "POST", json=order)["id"]
call(f"orders/{oid}", "DELETE")
start, end = s["start_date"], s["end_date"]
order.update(
    draft=False,
    number="ДЕМО-ОД",
    details={
        "bossControl": "Иванов И. И.",
        "bossMethod": "Петров П. П.",
        "eventsStartDate": start,
        "eventsEndDate": end,
        "seminarDate": start,
        "preparationStartDate": start,
        "preparationEndDate": start,
        "testingStartDate": start,
        "testingEndDate": end,
        "surveyStartDate": start,
        "surveyEndDate": end,
        "surveySummaryDate": end,
        "resultsProcessingStartDate": end,
        "checkSummaryDate": end,
        "electronicReportDeadline": end,
    },
)
call("orders", "POST", json=order)
print("orders ok")
gid = call("groups")["items"][-1]["id"]
call(
    "recommendations",
    "PUT",
    json={"changes": [dict(group_id=gid, period_id=sid, recommended=True, expected_version=0)]},
)
assert call(f"recommendations/history?group_id={gid}")["items"]
assert call(f"recommendations/export?period_id={sid}").startswith(b"PK")
print("recommendations ok")
login("CHAIR_HEAD")
call(
    "workflow/participation",
    "PUT",
    json=dict(group_id=gid, period_id=sid, participates=True, discipline_ids=[1, 2]),
)
tid = next(
    t["id"] for t in call(f"workflow/testing?period_id={sid}")["items"] if t["group_id"] == gid
)
uid = call(f"workflow/testing/{tid}/eligible-teachers")["items"][0]["id"]
call(
    f"workflow/testing/{tid}/assignments",
    "PUT",
    json=dict(teacher_ids=[uid], room="303", start_date=s["start_date"], end_date=s["end_date"]),
)
login("TEACHER")
call(
    f"workflow/testing/{tid}/agreement",
    "PUT",
    json=dict(approved=True, scheduled_at=s["start_date"] + "T10:00:00+03:00"),
)
rid = call(f"report-workflow/testing/{tid}", "POST")["id"]
roster = call(f"workflow/testing/{tid}/roster")
assert roster
call(
    f"results/statement/{tid}",
    "PUT",
    json=dict(
        complete=True,
        roster_version=roster[0]["version"],
        rows=[
            dict(
                student_id=x["id"],
                participation_status="PASSED",
                testing_result=4,
                intermediate_result=5,
            )
            for x in roster
        ],
    ),
)
print("assignment and results ok")
pdf = call(f"exports/report/{tid}.pdf")
docx = call(f"exports/report/{tid}.docx")
assert pdf.startswith(b"%PDF") and docx.startswith(b"PK")
call(f"report-workflow/{rid}/file", "POST", files={"file": ("test.pdf", pdf, "application/pdf")})
login("DEPARTMENT_HEAD")
assert call(f"report-workflow/{rid}/file") == pdf
call(f"report-workflow/{rid}/review/electronic", "PUT", json=dict(approved=True))
print("report ok")
fac = login("DEPARTMENT_RESPONSIBLE")["department_id"]
path = f"report-workflow/schedules/{fac}/{sid}"
schedule = call(f"exports/schedule/{sid}.pdf?department_id={fac}")
item = call(path + "/file", "POST", files={"file": ("schedule.pdf", schedule, "application/pdf")})
login("DEPARTMENT_HEAD")
call(path + "/review", "PUT", json=dict(approved=True, version=item["version"]))
assert call(path)["status"] == "APPROVED"
print("schedule ok")
