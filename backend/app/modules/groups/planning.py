"""The EF planning window has eight history columns and three planning columns."""

import re
from collections import defaultdict
from datetime import date
from io import BytesIO
from zipfile import ZipFile

from fastapi import APIRouter, HTTPException, Response, UploadFile
from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.db.queries import (
    audit,
    current_semester,
    ensure_open,
    execute,
    lock_plan,
    one,
    rows,
    semester_position,
)
from app.modules.testing.router import department
from app.modules.users.dependencies import MANAGER_ROLES, Actor, Session, require_role

router = APIRouter(tags=["planning"])


def course(number, pos):
    match = re.fullmatch(r"([0-9]{2})[0-9]-[0-9]{3,4}", number.strip())
    if not match:
        return None
    n = pos // 2 - (pos % 2 == 0) - 2000 - int(match[1]) + 1
    return n if n > 0 else None


def eligible(group, pos):
    n = course(group["groupNumber"], pos)
    level = group["education_level"]
    if not n or not group["isActive"]:
        return False
    if level == "master":
        return n == 1
    return level in ("bachelor", "specialist") and (
        n == 1 and pos % 2 == 0 or 2 <= n <= (3 if level == "bachelor" else 4)
    )


class Change(BaseModel):
    groupId: int
    semesterId: int
    planned: bool


class Period(BaseModel):
    startDate: date
    endDate: date


class Version(BaseModel):
    currentSemesterId: int
    version: int = Field(ge=0)


class Patch(Version):
    changes: list[Change] = Field(max_length=10000)
    studentListFormationPeriod: Period | None = None


class Decision(BaseModel):
    studyProgramId: int
    course: int
    selectedGroupId: int | None
    reason: str = Field(default="", max_length=1000)


class Decisions(Version):
    decisions: list[Decision] = Field(min_length=1, max_length=1000)


def evaluate(groups, window, history, stored, tests, decision):
    """Advance the participation cycle once per semester, including simultaneous tests."""
    cells = {}
    desired = {}
    active = {g for g, v in groups.items() if any(eligible(v, s["pos"]) for s in window[8:])}
    visited = set()
    previous = set()
    previous_pos = None
    waiting = False
    allowed = set()
    for s in window:
        sid, pos = s["id"], s["pos"]
        if s["period"] == "past":
            selected = {g for g in active if history.get((g, sid))}
        else:
            population = {g for g in active if eligible(groups[g], pos)}
            if population <= visited:
                visited -= population
            available = population - visited
            if len(population) == 1:
                available = population.copy()
            elif len(population) == 2 and len(previous) == 1 or previous_pos == pos - 1:
                available -= previous
            confirmed = decision if s["period"] == "current" else None
            locked = {g for g in groups if (g, sid) in tests}
            manual = {g for g in groups if stored.get((g, sid)) == "manual"}
            if s["period"] == "current":
                allowed = available.copy()
            if confirmed:
                selected = {confirmed["selectedGroupId"]} if confirmed["selectedGroupId"] else set()
                for g in groups:
                    if (g, sid) in stored:
                        desired[g, sid] = stored[g, sid]
            else:
                selected = locked or manual
                if len(selected) > 1 or (
                    not locked and manual and (waiting or not manual <= available)
                ):
                    raise HTTPException(
                        409,
                        "Нарушена очерёдность групп профиля и курса. Проверьте связанные семестры",
                    )
                if not selected and not waiting and len(available) == 1:
                    selected = available.copy()
                for g in selected:
                    desired[g, sid] = (
                        stored.get((g, sid), "manual") if locked or manual else "automatic"
                    )
            for g in groups:
                reason = None
                if confirmed or locked:
                    reason = "Участие уже рассмотрено кафедрой"
                elif g not in population:
                    reason = "Группа не подходит по курсу, уровню образования или активности"
                elif waiting:
                    reason = "Сначала сохраните выбор в предыдущем семестре"
                elif len(available) == 1:
                    reason = "Автоматический подбор"
                elif g not in available:
                    reason = "Группа уже участвовала в этом цикле"
                cells[g, sid] = reason
            waiting = not selected and not confirmed and (waiting or len(available) > 1)
        if selected:
            previous = selected
            previous_pos = pos
            visited.update(active & selected)
            if visited == active:
                visited.clear()
    return desired, cells, allowed


async def snapshot(db, changes=(), dep=None, faculty=None, direction=None):
    now = semester_position()
    window = await rows(
        db,
        """SELECT id,semester_year semesterYear,semester_part semesterPart,
        semester_year*2+semester_part-1 pos,student_list_formation_start_date startDate,student_list_formation_end_date endDate
        FROM semesters WHERE semester_year*2+semester_part-1 BETWEEN :a AND :b ORDER BY pos""",
        a=now - 8,
        b=now + 2,
    )
    if [s["pos"] for s in window] != list(range(now - 8, now + 3)):
        raise HTTPException(
            409, "Заполните календарь из восьми прошлых, текущего и двух будущих семестров"
        )
    for s in window:
        s["period"] = "past" if s["pos"] < now else ("current" if s["pos"] == now else "future")
    current = window[8]
    sid = current["id"]
    state = await one(db, "SELECT * FROM testing_planning_state WHERE id=1")
    cohorts = defaultdict(dict)
    for g in await rows(
        db,
        """SELECT g.id groupId,g.group_number groupNumber,g.education_level,g.is_active isActive,
        p.id studyProgramId,p.name studyProgramName,p.cypher_of_the_direction cypherOfTheDirection,
        p.department_id dept,f.id facultyId,f.faculty_name facultyName
        FROM study_groups g JOIN study_programs p ON p.id=g.study_program_id
        LEFT JOIN departments d ON d.id=p.department_id LEFT JOIN faculties f ON f.id=d.faculty_id
        ORDER BY p.name,g.group_number""",
    ):
        n = course(g["groupNumber"], now)
        if n and g["education_level"]:
            cohorts[g["studyProgramId"], n][g["groupId"]] = g
    history = {}
    tests = {}
    for t in await rows(
        db,
        """SELECT t.group_id gid,t.semester_id sid,MAX(TRIM(t.status)='Completed') done,
        MAX(t.discipline_id IS NOT NULL OR t.report_id IS NOT NULL OR t.scheduled_date IS NOT NULL OR
        t.selection_period_start IS NOT NULL OR t.status IS NOT NULL OR
        EXISTS(SELECT 1 FROM testing_teacher_approval a WHERE a.testing_id=t.id)) started
        FROM testing t JOIN semesters s ON s.id=t.semester_id
        WHERE s.semester_year*2+s.semester_part-1 BETWEEN :a AND :b GROUP BY t.group_id,t.semester_id""",
        a=now - 8,
        b=now + 2,
    ):
        history[t["gid"], t["sid"]] = bool(t["done"])
        tests[t["gid"], t["sid"]] = bool(t["started"])
    decisions = {
        (d["program"], d["course"]): d
        for d in await rows(
            db,
            """SELECT study_program_id program,course,
        recommended_group_id recommendedGroupId,selected_group_id selectedGroupId,reason,decided_at decidedAt
        FROM group_participation_decisions WHERE semester_id=:sid""",
            sid=sid,
        )
    }
    stored = {
        (r["gid"], r["sid"]): r["author"]
        for r in await rows(
            db,
            """SELECT study_group_id gid,semester_id sid,author
        FROM recommendation_history WHERE semester_id IN (:a,:b,:c)""",
            a=sid,
            b=window[9]["id"],
            c=window[10]["id"],
        )
    }
    proposed = stored.copy()
    touched = set()
    for c in changes:
        key = (c.groupId, c.semesterId)
        if key in touched:
            raise HTTPException(422, "Повторное изменение ячейки")
        touched.add(key)
        if c.planned:
            proposed[key] = "manual"
        else:
            proposed.pop(key, None)
    expected = stored.copy()
    programs = []
    choices = []
    for (pid, n), groups in cohorts.items():
        first = next(iter(groups.values()))
        if (
            (dep and first["dept"] != dep)
            or (faculty and first["facultyId"] != faculty)
            or (direction and first["cypherOfTheDirection"] != direction)
        ):
            continue
        decision = decisions.get((pid, n))
        desired, cells, allowed = evaluate(groups, window, history, proposed, tests, decision)
        for key in cells:
            if key in touched:
                if cells[key] or stored.get(key) == "automatic":
                    raise HTTPException(
                        409, cells[key] or "Автоматический выбор недоступен для изменения"
                    )
                touched.remove(key)
            expected.pop(key, None)
        expected.update(desired)
        program = {
            k: first[k]
            for k in (
                "studyProgramId",
                "studyProgramName",
                "cypherOfTheDirection",
                "facultyId",
                "facultyName",
            )
        }
        program.update(course=n, groups=[], participationDecision=decision)
        for g, v in groups.items():
            program["groups"].append(
                dict(
                    groupId=g,
                    groupNumber=v["groupNumber"],
                    course=n,
                    isActive=bool(v["isActive"]),
                    testingHistory=[
                        dict(semesterId=s["id"], completed=history.get((g, s["id"])))
                        for s in window[:8]
                    ],
                    plannedTestings=[
                        dict(
                            semesterId=k,
                            planned=(g, k) in stored,
                            author=stored.get((g, k)),
                            editable=cells[g, k] is None,
                            restrictionReason=cells[g, k],
                        )
                        for k in [s["id"] for s in window[8:]]
                    ],
                )
            )
        programs.append(program)
        rec = next((g for g in groups if (g, sid) in stored), None)
        if stored.get((rec, sid)) == "automatic":
            allowed &= {rec}
        started = any(tests.get((g, sid)) for g in groups)
        choices.append(
            dict(
                studyProgramId=pid,
                course=n,
                recommendedGroupId=decision["recommendedGroupId"] if decision else rec,
                selectedGroupId=decision["selectedGroupId"] if decision else rec,
                reviewed=bool(decision),
                reason=decision["reason"] if decision else None,
                editable=not started,
                restrictionReason="Организация проверки началась" if started else None,
                eligibleGroupIds=sorted(allowed),
            )
        )
    if touched:
        raise HTTPException(422, "Неизвестная группа или семестр")
    stale = stored != expected
    if stale:
        for p in programs:
            for g in p["groups"]:
                for cell in g["plannedTestings"]:
                    cell.update(editable=False, restrictionReason="Пересчитайте план")
    plan = dict(
        currentSemesterId=sid,
        version=state["version"],
        requiresRecalculation=stale,
        studyPrograms=programs,
        semesters=[
            {k: s[k] for k in ("id", "semesterYear", "semesterPart", "period")} for s in window
        ],
        studentListFormationPeriod={k: current[k] for k in ("startDate", "endDate")}
        if current["startDate"] and current["endDate"]
        else None,
    )
    return plan, choices, stored, expected


async def sync(db, actor, changes=()):
    plan, _, stored, desired = await snapshot(db, changes)
    for gid, sid in sorted(stored.keys() | desired.keys()):
        if stored.get((gid, sid)) != desired.get((gid, sid)):
            await audit(
                db,
                actor,
                "recommendation.change",
                "study_group",
                gid,
                stored.get((gid, sid)),
                desired.get((gid, sid)),
                reason=str(sid),
            )
    for gid, sid in stored.keys() - desired.keys():
        await execute(
            db,
            "DELETE FROM recommendation_history WHERE study_group_id=:g AND semester_id=:s",
            g=gid,
            s=sid,
        )
    for (gid, sid), author in desired.items():
        if stored.get((gid, sid)) != author:
            await execute(
                db,
                """INSERT INTO recommendation_history(study_group_id,semester_id,author,user_id)
                VALUES(:g,:s,:a,:u) ON DUPLICATE KEY UPDATE author=:a,user_id=:u""",
                g=gid,
                s=sid,
                a=author,
                u=actor.id if author == "manual" else None,
            )
    await execute(
        db,
        """UPDATE testing_planning_state SET version=version+1,current_semester_id=:sid,
        initialized_at=UTC_TIMESTAMP(6) WHERE id=1""",
        sid=plan["currentSemesterId"],
    )


async def initialized(db):
    return bool(
        await rows(
            db,
            """SELECT p.id FROM testing_planning_state p JOIN semesters s ON s.id=p.current_semester_id
        WHERE p.id=1 AND p.initialized_at IS NOT NULL AND s.semester_year*2+s.semester_part-1=:pos""",
            pos=semester_position(),
        )
    )


async def guard(db, data):
    state = await lock_plan(db)
    if (
        state["version"] != data.version
        or state["current_semester_id"] != data.currentSemesterId
        or not await initialized(db)
    ):
        raise HTTPException(409, "План изменился. Обновите таблицу")


@router.get("/planning")
async def get_plan(
    db: Session, actor: Actor, facultyId: int | None = None, cypherOfTheDirection: str | None = None
):
    require_role(actor, MANAGER_ROLES)
    if not await initialized(db):
        return Response(status_code=204)
    return (await snapshot(db, faculty=facultyId, direction=cypherOfTheDirection))[0]


@router.post("/planning/autofill")
async def autofill(db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    async with db.begin():
        await lock_plan(db)
        await ensure_open(db, (await current_semester(db))["id"])
        await sync(db, actor)
        return (await snapshot(db))[0]


@router.patch("/planning")
async def update_plan(data: Patch, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    async with db.begin():
        await guard(db, data)
        await ensure_open(db, data.currentSemesterId)
        period = data.studentListFormationPeriod
        if not period and not data.changes:
            raise HTTPException(422, "Нет изменений")
        if period:
            if period.startDate > period.endDate:
                raise HTTPException(422, "Проверьте даты формирования списка")
            await execute(
                db,
                """UPDATE semesters SET student_list_formation_start_date=:startDate,
                student_list_formation_end_date=:endDate WHERE id=:sid""",
                sid=data.currentSemesterId,
                **period.model_dump(),
            )
        await sync(db, actor, data.changes)
        return (await snapshot(db))[0]


@router.get("/department/groups")
async def hod(db: Session, actor: Actor):
    dep = department(actor)
    result = await one(
        db, "SELECT id departmentId,name departmentName FROM departments WHERE id=:dep", dep=dep
    )
    plan, choices = (await snapshot(db, dep=dep))[:2] if await initialized(db) else (None, [])
    return dict(**result, plan=plan, choices=choices)


@router.patch("/department/groups")
async def decide(data: Decisions, db: Session, actor: Actor):
    dep = department(actor)
    async with db.begin():
        await guard(db, data)
        await ensure_open(db, data.currentSemesterId)
        plan, choices, *_ = await snapshot(db, dep=dep)
        options = {
            (c["studyProgramId"], c["course"]): (c, p)
            for c, p in zip(choices, plan["studyPrograms"])
        }
        sid = data.currentSemesterId
        for d in data.decisions:
            key = (d.studyProgramId, d.course)
            if key not in options:
                raise HTTPException(422, "Проверьте профиль и курс")
            choice, program = options.pop(key)
            gid = d.selectedGroupId
            rec = choice["recommendedGroupId"]
            if not choice["editable"] or (gid and gid not in choice["eligibleGroupIds"]):
                raise HTTPException(409, "Нельзя заменить группу")
            if gid is not None and gid <= 0 or rec and rec != gid and not d.reason.strip():
                raise HTTPException(422, "Укажите причину отклонения рекомендации")
            await execute(
                db,
                """INSERT INTO group_participation_decisions(study_program_id,course,semester_id,
                recommended_group_id,selected_group_id,reason,decided_by_user_id,decided_at)
                VALUES(:p,:n,:s,:r,:g,:why,:uid,UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE
                selected_group_id=:g,reason=:why,decided_by_user_id=:uid,decided_at=UTC_TIMESTAMP(6)""",
                p=d.studyProgramId,
                n=d.course,
                s=sid,
                r=rec,
                g=gid,
                why=d.reason.strip() or None,
                uid=actor.id,
            )
            decision = await one(
                db,
                "SELECT id FROM group_participation_decisions WHERE study_program_id=:p AND course=:n AND semester_id=:s",
                p=d.studyProgramId,
                n=d.course,
                s=sid,
            )
            for g in program["groups"]:
                if g["groupId"] != gid:
                    await execute(
                        db,
                        """DELETE FROM testing WHERE group_id=:g AND semester_id=:s AND discipline_id IS NULL
                        AND report_id IS NULL AND status IS NULL AND scheduled_date IS NULL AND selection_period_start IS NULL
                        AND NOT EXISTS(SELECT 1 FROM testing_teacher_approval a WHERE a.testing_id=testing.id)""",
                        g=g["groupId"],
                        s=sid,
                    )
            if gid:
                slots = await rows(
                    db, "SELECT id FROM testing WHERE group_id=:g AND semester_id=:s", g=gid, s=sid
                )
                await execute(
                    db,
                    "UPDATE testing SET group_participation_decision_id=:d WHERE group_id=:g AND semester_id=:s",
                    d=decision["id"],
                    g=gid,
                    s=sid,
                )
                for _ in range(2 - len(slots)):
                    await execute(
                        db,
                        """INSERT INTO testing(group_id,semester_id,group_participation_decision_id,recommendation_history_id)
                        VALUES(:g,:s,:d,(SELECT id FROM recommendation_history WHERE study_group_id=:g AND semester_id=:s))""",
                        g=gid,
                        s=sid,
                        d=decision["id"],
                    )
        await sync(db, actor)
        return await hod(db, actor)


HEADERS = ("Номер группы", "Год", "Семестр")


@router.get("/planning/history/template")
async def template(actor: Actor):
    require_role(actor, MANAGER_ROLES)
    book = Workbook()
    book.active.append(HEADERS)
    buf = BytesIO()
    book.save(buf)
    return Response(
        buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=history.xlsx"},
    )


def read_history(blob):
    try:
        with ZipFile(BytesIO(blob)) as archive:
            if (
                len(archive.infolist()) > 256
                or sum(i.file_size for i in archive.infolist()) > 24 * 1024**2
            ):
                raise ValueError
        book = load_workbook(BytesIO(blob), read_only=True, keep_links=False)
        sheet = book.worksheets[0]
        if (sheet.max_column or 0) > 3 or (sheet.max_row or 0) > 5001:
            raise ValueError
        records = sheet.iter_rows(values_only=True, max_col=3, max_row=5002)
        if next(records) != HEADERS:
            raise ValueError
        result = []
        for i, (number, year, part) in enumerate(records, 2):
            if (number, year, part) == (None, None, None):
                continue
            part = {"1": 1, "2": 2, "весна": 1, "осень": 2, "весенний": 1, "осенний": 2}.get(
                str(part).strip().lower()
            )
            if i > 5001 or not part or not str(year).isdigit() or not number:
                raise HTTPException(422, f"Ошибка в строке {i}")
            result.append((str(number).strip(), int(year), part))
        if not result:
            raise ValueError
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "Используйте шаблон XLSX, не более 5000 строк") from exc


@router.post("/planning/history")
async def history(file: UploadFile, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    blob = await file.read(5 * 1024**2 + 1)
    if len(blob) > 5 * 1024**2:
        raise HTTPException(413, "Файл больше 5 МБ")
    records = await run_in_threadpool(read_history, blob)
    async with db.begin():
        await lock_plan(db)
        groups = defaultdict(list)
        semesters = defaultdict(list)
        for g in await rows(db, "SELECT id,group_number FROM study_groups"):
            groups[g["group_number"].strip()].append(g["id"])
        for s in await rows(
            db,
            "SELECT * FROM semesters WHERE semester_year*2+semester_part-1<:pos",
            pos=semester_position(),
        ):
            semesters[s["semester_year"], s["semester_part"]].append(s["id"])
        keys = set()
        for number, year, part in records:
            if len(groups[number]) != 1 or len(semesters[year, part]) != 1:
                raise HTTPException(
                    422, f"Проверьте группу {number} и прошедший семестр {year}/{part}"
                )
            keys.add((groups[number][0], semesters[year, part][0]))
        keys -= {
            (r["group_id"], r["semester_id"])
            for r in await rows(
                db, "SELECT group_id,semester_id FROM testing WHERE TRIM(status)='Completed'"
            )
        }
        if keys:
            for semester_id in {s for _, s in keys}:
                await ensure_open(db, semester_id)
            for g, s in keys:
                await execute(
                    db,
                    "INSERT INTO testing(group_id,semester_id,status) VALUES(:g,:s,'Completed')",
                    g=g,
                    s=s,
                )
            await execute(db, "UPDATE testing_planning_state SET version=version+1 WHERE id=1")
            if await initialized(db):
                await snapshot(db)
    return dict(added=len(keys), skipped=len(records) - len(keys))
