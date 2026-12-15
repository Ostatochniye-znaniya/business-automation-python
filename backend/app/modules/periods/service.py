from datetime import date

from app.api.common import latest
from app.db.queries import academic_year, rows, semester_label, semester_position


async def calendar(db):
    policies = await latest(db, "py.period")
    result = {}
    for s in await rows(
        db,
        """SELECT s.*,EXISTS(SELECT 1 FROM audit_logs WHERE action='semester.close' AND entity_type='semester' AND entity_id=CAST(s.id AS CHAR)) closed,
        (SELECT requires_paper_reports FROM orders WHERE semester_id=s.id AND status='issued' ORDER BY id DESC LIMIT 1) paper
        FROM semesters s ORDER BY semester_year DESC,semester_part DESC""",
    ):
        y, p, i = s["semester_year"], s["semester_part"], s["id"]
        pos = y * 2 + p - 1
        item = dict(
            id=i,
            name=semester_label(y, p),
            academic_year=academic_year(y, p),
            semester=3 - p,
            start_date=date(y, 2, 1) if p == 1 else date(y, 9, 1),
            end_date=date(y, 8, 31) if p == 1 else date(y + 1, 1, 31),
            status="OPEN"
            if pos == semester_position()
            else "DRAFT"
            if pos > semester_position()
            else "CLOSED",
            paper_reports_required=False,
        )
        # These UI preferences have no column on a KnowledgeApp semester.
        # Never let an earlier snapshot overwrite the semester identity or year.
        preferences = policies.get(i, {})
        for key in ("name", "start_date", "end_date", "status", "paper_reports_required"):
            if key in preferences:
                item[key] = preferences[key]
        # Audit snapshots use JSON dates while defaults already use date objects.
        for field in ("start_date", "end_date"):
            if isinstance(item[field], str):
                item[field] = date.fromisoformat(item[field])
        if s["paper"] is not None:
            item["paper_reports_required"] = bool(s["paper"])
        if s["closed"]:
            item["status"] = "CLOSED"
        result[i] = item
    return result
