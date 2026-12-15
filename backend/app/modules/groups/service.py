from app.db.queries import rows
from app.modules.departments.units import department_key

GROUPS = """SELECT g.id,g.group_number name,g.study_program_id,p.department_id chair,d.faculty_id,
    CASE WHEN g.group_number REGEXP '^[0-9]{2}' THEN 2000+CAST(LEFT(g.group_number,2) AS UNSIGNED) END admission_year,NULL external_id
    FROM study_groups g LEFT JOIN study_programs p ON p.id=g.study_program_id LEFT JOIN departments d ON d.id=p.department_id
    WHERE g.is_active=1 ORDER BY g.id"""


async def group_rows(db):
    data = await rows(db, GROUPS)
    for item in data:
        item["department_id"] = department_key(item.pop("chair"))
    return data
