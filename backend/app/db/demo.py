"""Explicit, repeatable fixture for an empty, EF-migrated development database."""

from app.db.queries import execute, lock_plan, rows, semester_position
from app.modules.users.identity import DEMO_PREFIX, ROLE_NAMES


async def seed_demo(db):
    await lock_plan(db)
    if await rows(db, "SELECT id FROM users WHERE external_id=:ext", ext=DEMO_PREFIX + "admin"):
        return
    for table in ("users", "study_groups", "faculties", "testing"):
        if await rows(db, f"SELECT id FROM {table} LIMIT 1"):
            raise RuntimeError("Для демо нужна пустая база EF")
    position = semester_position()
    for i in range(position - 8, position + 3):
        if not await rows(
            db,
            "SELECT id FROM semesters WHERE semester_year=:y AND semester_part=:p",
            y=i // 2,
            p=i % 2 + 1,
        ):
            await execute(
                db,
                "INSERT INTO semesters (semester_year,semester_part,year_part) VALUES (:y,:p,:yp)",
                y=i // 2,
                p=i % 2 + 1,
                yp=2 - i % 2,
            )
    faculty = (
        await execute(db, "INSERT INTO faculties (faculty_name) VALUES ('Институт информатики')")
    ).lastrowid
    dep = (
        await execute(
            db,
            "INSERT INTO departments (name,faculty_id) VALUES ('Информационные системы',:f)",
            f=faculty,
        )
    ).lastrowid
    program = (
        await execute(
            db,
            """INSERT INTO study_programs (name,department_id,cypher_of_the_direction)
        VALUES ('Программная инженерия',:d,'09.03.04')""",
            d=dep,
        )
    ).lastrowid
    users = {}
    for code, label in ROLE_NAMES.items():
        roles = await rows(db, "SELECT id FROM roles WHERE role_name=:label", label=label)
        rid = (
            roles[0]["id"]
            if roles
            else (
                await execute(db, "INSERT INTO roles (role_name) VALUES (:name)", name=label)
            ).lastrowid
        )
        users[code] = (
            await execute(
                db,
                """INSERT INTO users (external_id,name,email,department_id,faculty_id)
            VALUES (:ext,:name,:email,:d,:f)""",
                ext=DEMO_PREFIX + code,
                name="Демо " + label,
                email=code + "@example.invalid",
                d=dep,
                f=faculty,
            )
        ).lastrowid
        await execute(
            db, "INSERT INTO user_role(user_id,role_id) VALUES (:u,:r)", u=users[code], r=rid
        )
    for name in ("Базы данных", "Алгоритмы", "Архитектура ПО"):
        did = (
            await execute(
                db, "INSERT INTO disciplines(name,department_id) VALUES (:n,:d)", n=name, d=dep
            )
        ).lastrowid
        await execute(db, "INSERT INTO study_program_disciplines VALUES (:p,:d)", p=program, d=did)
        await execute(
            db,
            "INSERT INTO discipline_teacher(discipline_id,responsible_teacher_id) VALUES (:d,:u)",
            d=did,
            u=users["teacher"],
        )
    year = position // 2 - (position % 2 == 0) - 1
    first_tid = None
    first_group = None
    for i in range(1, 4):
        group_name = f"{year % 100:02}1-10{i}"
        gid = (
            await execute(
                db,
                """INSERT INTO study_groups(group_number,study_program_id,is_active,education_level)
            VALUES (:n,:p,1,'bachelor')""",
                n=group_name,
                p=program,
            )
        ).lastrowid
        await execute(
            db,
            """INSERT INTO audit_logs(created_at,actor_name,action,entity_type,entity_id,new_state)
            VALUES (UTC_TIMESTAMP(6),'Demo','py.group','study_group',:g,
                JSON_OBJECT('admission_year',:y,'study_form','full_time'))""",
            g=str(gid),
            y=year,
        )
        for j, name in enumerate(("Иванова Анна", "Петров Павел", "Смирнова Софья")):
            uid = (
                users["student"]
                if (i, j) == (1, 0)
                else (
                    await execute(db, "INSERT INTO users(name) VALUES (:name)", name=name)
                ).lastrowid
            )
            await execute(
                db, "INSERT INTO students (user_id,group_id) VALUES (:u,:g)", u=uid, g=gid
            )
        if i == 3:
            continue
        sid = (
            await rows(
                db,
                "SELECT id FROM semesters WHERE semester_year=:y AND semester_part=:p",
                y=position // 2,
                p=position % 2 + 1,
            )
        )[0]["id"]
        await execute(
            db,
            "INSERT INTO recommendation_history(study_group_id,semester_id,user_id) VALUES (:g,:s,:u)",
            g=gid,
            s=sid,
            u=users["lpr"],
        )
        for d in await rows(db, "SELECT id FROM disciplines ORDER BY id LIMIT 2"):
            rid = (
                await execute(
                    db,
                    "INSERT INTO reports(discipline_id,teacher_id,status) VALUES(:d,:u,'Draft')",
                    d=d["id"],
                    u=users["teacher"],
                )
            ).lastrowid
            tid = (
                await execute(
                    db,
                    """INSERT INTO testing(group_id,discipline_id,semester_id,status,report_id,room,scheduled_date,scheduled_time,is_in_person,selection_period_start,selection_period_end)
                VALUES(:g,:d,:s,'InProgress',:r,'101',CURDATE(),'10:00:00',1,CURDATE(),DATE_ADD(CURDATE(),INTERVAL 14 DAY))""",
                    g=gid,
                    d=d["id"],
                    s=sid,
                    r=rid,
                )
            ).lastrowid
            if first_tid is None:
                first_tid = tid
                first_group = group_name
            await execute(
                db,
                "INSERT INTO testing_teacher_approval(testing_id,teacher_id,status) VALUES(:t,:u,'approved')",
                t=tid,
                u=users["teacher"],
            )
    if first_tid is not None:
        await execute(
            db,
            """INSERT INTO workflow_notifications
            (recipient_user_id, testing_id, type, title, message, created_at)
            VALUES (:u, :t, 'testing_assigned', 'Назначена проверка', :msg, UTC_TIMESTAMP(6))""",
            u=users["teacher"],
            t=first_tid,
            msg=(
                f"Вам назначена проверка группы {first_group} по дисциплине «Базы данных». "
                "Проверьте дату и согласуйте время."
            ),
        )
        await execute(
            db,
            """INSERT INTO workflow_notifications
            (recipient_department_id, testing_id, type, title, message, created_at)
            VALUES (:d, :t, 'testing_approved', 'Преподаватель подтвердил время', :msg, UTC_TIMESTAMP(6))""",
            d=dep,
            t=first_tid,
            msg=(
                f"Демо Преподаватель подтвердил(а) время проверки группы {first_group} "
                "по дисциплине «Базы данных»."
            ),
        )
