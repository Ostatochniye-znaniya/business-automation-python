from app.api.common import latest
from app.db.queries import rows
from app.modules.departments.units import department_key

GROUPS = """SELECT g.id,g.group_number name,g.study_program_id,p.department_id chair,d.faculty_id,
    g.education_level
    FROM study_groups g LEFT JOIN study_programs p ON p.id=g.study_program_id LEFT JOIN departments d ON d.id=p.department_id
    WHERE g.is_active=1 ORDER BY g.id"""


async def group_rows(db):
    data = await rows(db, GROUPS)
    attrs = await latest(db, "py.group")
    for item in data:
        extra = attrs.get(item["id"], {})
        for key in ("admission_year", "study_form", "external_id"):
            item[key] = extra.get(key)
        if "period_ids" in extra:
            item["period_ids"] = extra["period_ids"]
        item["department_id"] = department_key(item.pop("chair"))
    return data


def group_course(admission_year: int | None, academic_year: str | None) -> int | None:
    if admission_year is None or not academic_year:
        return None
    start = int(academic_year.split("/")[0])
    return start - admission_year + 1 if start >= admission_year else None
