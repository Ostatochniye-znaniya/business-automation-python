from datetime import date
from time import perf_counter

from sqlalchemy import event

from app.core.enums import DepartmentType
from app.modules.dashboard.service import DashboardService
from app.modules.departments.models import Department
from app.modules.periods.models import TestingPeriod as Period


async def test_dashboard_queries_stay_constant_as_faculties_grow(db_session, record_property):
    period = Period(
        name="Performance test",
        academic_year="2026/2027",
        semester=1,
        start_date=date(2026, 9, 1),
        end_date=date(2026, 12, 31),
    )
    db_session.add(period)
    await db_session.flush()
    period_id = period.id
    connection = (await db_session.connection()).sync_connection

    async def measure(first, last):
        db_session.add_all(
            Department(name=f"Faculty {i}", type=DepartmentType.FACULTY)
            for i in range(first, last + 1)
        )
        await db_session.flush()
        db_session.expire_all()
        queries = 0

        def count(*args):
            nonlocal queries
            queries += 1

        event.listen(connection, "before_cursor_execute", count)
        start = perf_counter()
        try:
            dashboard = await DashboardService(db_session).get_dashboard(period_id)
        finally:
            elapsed = perf_counter() - start
            event.remove(connection, "before_cursor_execute", count)
        record_property(f"dashboard_{last}_faculties_seconds", elapsed)
        record_property(f"dashboard_{last}_faculties_queries", queries)
        assert len(dashboard.departments) == last
        return queries

    one = await measure(1, 1)
    fifty = await measure(2, 50)
    assert one == fifty <= 7
