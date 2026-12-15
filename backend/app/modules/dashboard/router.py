from collections import defaultdict

from fastapi import APIRouter

from app.modules.testing.service import checks
from app.modules.users.identity import Actor, Session

router = APIRouter()


@router.get("/dashboard")
async def dashboard(period_id: int, db: Session, actor: Actor):
    by = defaultdict(list)
    for r in await checks(db, actor, period_id):
        if r["status"] != "CANCELLED":
            by[r["faculty_id"]].append(r)
    result = []
    for i, tests in by.items():

        def count(key, value):
            return sum(r[key] == value for r in tests)

        groups = len({r["group_id"] for r in tests})
        result.append(
            dict(
                id=i,
                name=tests[0]["faculty_name"],
                groups=dict(required=groups, actual=groups),
                disciplines=dict(required=2 * groups, actual=len(tests)),
                reports=dict(
                    electronic_submitted=count("electronic_status", "APPROVED"),
                    electronic_with_issues=count("electronic_status", "REJECTED"),
                    paper_submitted=count("paper_status", "APPROVED"),
                    paper_with_issues=count("paper_status", "REJECTED"),
                ),
                all_submitted=count("final_status", "COMPLETE") == len(tests),
            )
        )
    return dict(departments=result)
