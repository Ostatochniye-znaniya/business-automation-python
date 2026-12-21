from collections import defaultdict

from fastapi import APIRouter, Query

from app.modules.dashboard.schemas import FacultyStatistics
from app.modules.dashboard.service import faculty_statistics
from app.modules.testing.service import dashboard_checks
from app.modules.users.identity import Actor, Session

router = APIRouter()


@router.get("/dashboard")
async def dashboard(period_id: int, db: Session, actor: Actor):
    records, by_department = await dashboard_checks(db, actor, period_id)
    unit_key, label = (
        ("department_id", "department_name") if by_department else ("faculty_id", "faculty_name")
    )
    by = defaultdict(list)
    for r in records:
        if r["status"] != "CANCELLED":
            by[r[unit_key]].append(r)
    result = []
    for i, tests in by.items():

        def count(key, value):
            return sum(r[key] == value for r in tests)

        groups = len({r["group_id"] for r in tests})
        result.append(
            dict(
                id=i,
                faculty_id=tests[0]["faculty_id"],
                name=tests[0][label],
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


@router.get("/dashboard/details")
async def dashboard_details(
    db: Session, actor: Actor, period_id: int = Query(gt=0), faculty_id: int = Query(gt=0)
) -> FacultyStatistics:
    return await faculty_statistics(db, actor, period_id, faculty_id)
