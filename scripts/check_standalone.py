"""Read-only demo checks through the public API, except for starting demo sessions."""

import sys

import httpx


def verify(base):
    with httpx.Client(base_url=base.rstrip("/") + "/", timeout=30) as c:

        def get(path):
            r = c.get(path)
            r.raise_for_status()
            return r.json()

        users = get("auth/dev-users")
        assert isinstance(users, list) and len(users) >= 7
        for user in users:
            role = user["role"]
            resp = c.post("auth/dev-login", json={"user_id": user["id"]})
            resp.raise_for_status()
            assert get("auth/me")["id"] == user["id"]
            if role == "CHAIR_RESPONSIBLE":
                get("results/assessment-imports")
            elif role != "GUEST":
                sid = next(s["id"] for s in get("periods")["items"] if s["status"] == "OPEN")
                for path in ["groups", "departments", "disciplines", "users", "programs"]:
                    get(path)
                tests = get(f"workflow/testing?period_id={sid}")["items"]
                get(f"reports/overview?period_id={sid}")
                if role == "ADMIN":
                    assert get(f"dashboard?period_id={sid}")["departments"]
                    for path in [
                        "administration/users",
                        "administration/audit",
                        "administration/checks",
                        "administration/access-requests",
                        "groups/testing-overview",
                        f"periods/{sid}/closure-summary",
                        "students",
                        "orders",
                    ]:
                        get(path)
                if role == "TEACHER":
                    tid = tests[0]["id"]
                    assert get(f"workflow/testing/{tid}/roster")
                    get(f"results?knowledge_test_id={tid}")
            c.post("auth/logout").raise_for_status()
            assert c.get("auth/me").status_code in (401, 403)
            print(role, "ok")


if __name__ == "__main__":
    verify(sys.argv[1])
