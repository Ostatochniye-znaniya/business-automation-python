"""Department assignments and voting on the common EF testing slot."""

from datetime import date
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db.queries import current_semester, ensure_open, execute, lock_plan, one, rows
from app.modules.users.dependencies import Actor, Session, require_role

router = APIRouter(tags=["assignments"])
STARTS = ("09:00", "10:40", "12:40", "14:20", "16:00", "17:40", "19:20")
ENDS = ("10:30", "12:10", "14:10", "15:50", "17:30", "19:10", "20:50")


def department(actor):
    require_role(actor, {"hod"})
    if not actor.department_id:
        raise HTTPException(403, "Не определена кафедра")
    return actor.department_id


@router.get("/testing/pair-slots")
async def pairs(actor: Actor):
    return [
        dict(pairNumber=i, startsAt=start + ":00", endsAt=end + ":00")
        for i, (start, end) in enumerate(zip(STARTS, ENDS), 1)
    ]


TESTING = """SELECT t.id testingId,t.group_id groupId,t.discipline_id disciplineId,t.report_id reportId,
    t.semester_id semesterId,g.group_number groupName,d.name disciplineName,gd.name groupDepartmentName,
    gf.faculty_name groupFacultyName,dd.name disciplineDepartmentName,
    gd.id groupDept,dd.id disciplineDept,NOT(gd.faculty_id <=> dd.faculty_id) externalFaculty,
    t.selection_period_start periodStart,t.selection_period_end periodEnd,
    t.recommended_date recommendedDate,t.recommended_pair recommendedPair,
    DATE(t.scheduled_date) scheduledDate,TIME_FORMAT(t.scheduled_time,'%H:%i:%s') scheduledTime,
    t.scheduled_pair scheduledPair,t.external_request_sent_at externalRequestSentAt,
    t.is_in_person isInPerson,t.room,t.lms_url lmsUrl,t.status,
    (r.file_path IS NOT NULL OR EXISTS (SELECT 1 FROM testing_student_results sr WHERE sr.testing_id=t.id)) hasResults
    FROM testing t JOIN study_groups g ON g.id=t.group_id JOIN study_programs p ON p.id=g.study_program_id
    JOIN disciplines d ON d.id=t.discipline_id LEFT JOIN departments gd ON gd.id=p.department_id
    LEFT JOIN departments dd ON dd.id=d.department_id LEFT JOIN faculties gf ON gf.id=gd.faculty_id
    LEFT JOIN reports r ON r.id=t.report_id """
APPROVALS = """SELECT a.testing_id testingId,a.teacher_id teacherId,u.name teacherName,
    COALESCE(a.status,'pending') status,a.comment,a.responded_at respondedAt
    FROM testing_teacher_approval a JOIN users u ON u.id=a.teacher_id """


def manager(t):
    if t["externalFaculty"]:
        return t["disciplineDept"] if t["externalRequestSentAt"] else None
    return t["groupDept"]


def mutable(t):
    return not t["hasResults"] and (t["status"] or "").lower() not in (
        "completed",
        "cancelled",
        "canceled",
    )


async def notify(db, tid, kind, title, message, *, uid=None, dep=None):
    if uid or dep:
        await execute(
            db,
            """INSERT INTO workflow_notifications
           (recipient_user_id,recipient_department_id,testing_id,type,title,message,created_at)
           VALUES (:uid,:dep,:tid,:kind,:title,:message,UTC_TIMESTAMP(6))""",
            uid=uid,
            dep=dep,
            tid=tid,
            kind=kind,
            title=title,
            message=message[:1000],
        )


async def get_testing(db, actor, tid, *, teacher=False, outgoing=False, write=False):
    if write:
        await lock_plan(db)
    t = await one(db, TESTING + " WHERE t.id=:tid" + (" FOR UPDATE OF t" if write else ""), tid=tid)
    t["teachers"] = await rows(db, APPROVALS + " WHERE a.testing_id=:tid", tid=tid)
    if teacher:
        require_role(actor, {"teacher"})
        if actor.id not in {a["teacherId"] for a in t["teachers"]}:
            raise HTTPException(404, "Назначение не найдено")
    elif department(actor) != (t["groupDept"] if outgoing else manager(t)):
        raise HTTPException(403, "Назначение доступно другой кафедре")
    if write:
        await ensure_open(db, t["semesterId"])
    if write and not mutable(t):
        raise HTTPException(409, "Нельзя менять проверку с результатами или закрытую проверку")
    return t


@router.get("/testing")
async def testings(db: Session, actor: Actor):
    dep = department(actor)
    semester = (await current_semester(db))["id"]
    result = await rows(
        db,
        TESTING
        + """ WHERE t.semester_id=:sid AND (gd.id=:dep OR
        (dd.id=:dep AND NOT(gd.faculty_id <=> dd.faculty_id) AND t.external_request_sent_at IS NOT NULL))
        ORDER BY g.group_number,d.name,t.id""",
        dep=dep,
        sid=semester,
    )
    by_id = {}
    for t in result:
        t["kind"] = (
            "own"
            if not t["externalFaculty"]
            else ("outgoing" if dep == t["groupDept"] else "incoming")
        )
        t["canManage"] = dep == manager(t) and mutable(t)
        t["teachers"] = []
        by_id[t["testingId"]] = t
    for a in await rows(
        db,
        APPROVALS + " JOIN testing t ON t.id=a.testing_id WHERE t.semester_id=:sid",
        sid=semester,
    ):
        if a["testingId"] in by_id:
            by_id[a["testingId"]]["teachers"].append(a)
    return result


@router.post("/testing/{tid}/external-request")
async def external(tid: int, db: Session, actor: Actor):
    async with db.begin():
        t = await get_testing(db, actor, tid, outgoing=True, write=True)
        if not t["externalFaculty"] or not t["disciplineDept"]:
            raise HTTPException(422, "Для этой дисциплины заявка недоступна")
        if not t["externalRequestSentAt"]:
            await execute(
                db,
                "UPDATE testing SET external_request_sent_at=UTC_TIMESTAMP(6) WHERE id=:tid",
                tid=tid,
            )
            await notify(
                db,
                tid,
                "external_request",
                "Заявка на проверку",
                f"{t['groupName']}, {t['disciplineName']}",
                dep=t["disciplineDept"],
            )
        return await one(
            db,
            "SELECT external_request_sent_at externalRequestSentAt FROM testing WHERE id=:tid",
            tid=tid,
        )


@router.get("/testing/{tid}/teacher-assignments")
async def assignments(tid: int, db: Session, actor: Actor):
    return await get_testing(db, actor, tid)


async def candidates(db, t):
    return await rows(
        db,
        """SELECT DISTINCT u.id teacherId,u.name teacherName FROM discipline_teacher dt
        JOIN users u ON u.id=dt.responsible_teacher_id WHERE dt.discipline_id=:did ORDER BY u.name""",
        did=t["disciplineId"],
    )


@router.get("/testing/{tid}/available-teachers")
async def available(tid: int, db: Session, actor: Actor):
    return await candidates(db, await get_testing(db, actor, tid))


class Assignment(BaseModel):
    periodStart: date
    periodEnd: date
    teacherIds: list[int] = Field(min_length=1, max_length=100)
    recommendedDate: date | None = None
    recommendedPair: int | None = Field(default=None, ge=1, le=7)


async def reset(db, tid):
    await execute(
        db,
        """UPDATE testing_teacher_approval SET status='pending',comment=NULL,responded_at=NULL
        WHERE testing_id=:tid""",
        tid=tid,
    )


@router.put("/testing/{tid}/teacher-assignments")
async def assign(tid: int, data: Assignment, db: Session, actor: Actor):
    async with db.begin():
        t = await get_testing(db, actor, tid, write=True)
        if (
            data.periodStart > data.periodEnd
            or (data.recommendedDate is None) != (data.recommendedPair is None)
            or (
                data.recommendedDate
                and not data.periodStart <= data.recommendedDate <= data.periodEnd
            )
        ):
            raise HTTPException(422, "Проверьте период, рекомендуемую дату и пару")
        old = {a["teacherId"] for a in t["teachers"]}
        new = set(data.teacherIds)
        if len(new) != len(data.teacherIds) or new - {
            a["teacherId"] for a in await candidates(db, t)
        }:
            raise HTTPException(422, "Выберите разных преподавателей этой дисциплины")
        changed = (t["periodStart"], t["periodEnd"]) != (data.periodStart, data.periodEnd)
        for uid in old - new:
            await execute(
                db,
                "DELETE FROM testing_teacher_approval WHERE testing_id=:tid AND teacher_id=:uid",
                tid=tid,
                uid=uid,
            )
        for uid in new - old:
            await execute(
                db,
                "INSERT INTO testing_teacher_approval(testing_id,teacher_id,status) VALUES(:tid,:uid,'pending')",
                tid=tid,
                uid=uid,
            )
        if changed:
            await reset(db, tid)
            await execute(
                db,
                "UPDATE testing SET scheduled_date=NULL,scheduled_time=NULL,scheduled_pair=NULL WHERE id=:tid",
                tid=tid,
            )
        elif t["scheduledDate"] and new - old:
            await check_slot(db, t, t["scheduledDate"], t["scheduledTime"], t["room"], t["lmsUrl"])
        await execute(
            db,
            """UPDATE testing SET selection_period_start=:periodStart,selection_period_end=:periodEnd,
            recommended_date=:recommendedDate,recommended_pair=:recommendedPair WHERE id=:tid""",
            tid=tid,
            **data.model_dump(),
        )
        for uid in new:
            if (
                changed
                or uid not in old
                or (t["recommendedDate"], t["recommendedPair"])
                != (data.recommendedDate, data.recommendedPair)
            ):
                await notify(
                    db,
                    tid,
                    "testing_assigned",
                    "Назначение на проверку",
                    f"{t['groupName']}, {t['disciplineName']}, {data.periodStart} — {data.periodEnd}",
                    uid=uid,
                )
        return await get_testing(db, actor, tid)


def teacher_view(t, a):
    return {
        **{
            k: t[k]
            for k in (
                "testingId",
                "semesterId",
                "reportId",
                "groupName",
                "disciplineName",
                "scheduledDate",
                "scheduledTime",
                "scheduledPair",
                "recommendedDate",
                "recommendedPair",
                "room",
                "lmsUrl",
            )
        },
        "isInPerson": None if t["isInPerson"] is None else bool(t["isInPerson"]),
        "selectionPeriodStart": t["periodStart"],
        "selectionPeriodEnd": t["periodEnd"],
        "approvalStatus": a["status"],
        "comment": a["comment"],
        "respondedAt": a["respondedAt"],
    }


@router.get("/teacher/testing")
async def mine(db: Session, actor: Actor):
    require_role(actor, {"teacher"})
    approvals = {
        a["testingId"]: a
        for a in await rows(db, APPROVALS + "WHERE a.teacher_id=:uid", uid=actor.id)
    }
    tests = await rows(
        db,
        TESTING
        + """JOIN testing_teacher_approval a ON a.testing_id=t.id
        WHERE a.teacher_id=:uid ORDER BY t.id DESC""",
        uid=actor.id,
    )
    return [teacher_view(t, approvals[t["testingId"]]) for t in tests]


class Slot(BaseModel):
    date: date
    pairNumber: int = Field(ge=1, le=7)


class Delivery(BaseModel):
    isInPerson: bool
    room: str | None = Field(default=None, max_length=255)
    lmsUrl: str | None = Field(default=None, max_length=2048)

    def location(self):
        room = (self.room or "").strip() if self.isInPerson else None
        url = (self.lmsUrl or "").strip() if not self.isInPerson else None
        if url:
            try:
                parsed = urlsplit(url)
                if parsed.scheme not in ("http", "https") or not parsed.hostname or " " in url:
                    raise ValueError
            except ValueError as exc:
                raise HTTPException(422, "Укажите корректную ссылку LMS") from exc
        return room or None, url or None


class Availability(Slot, Delivery):
    pass


class Rejection(BaseModel):
    comment: str = Field(min_length=1, max_length=1000)


async def check_slot(db, t, day, start, room, url):
    if not t["periodStart"] or not t["periodEnd"] or not t["periodStart"] <= day <= t["periodEnd"]:
        raise HTTPException(422, "Дата должна входить в период проверки")
    if await rows(
        db,
        """SELECT other.id FROM testing other WHERE other.id<>:tid
        AND DATE(other.scheduled_date)=:day AND ABS(TIME_TO_SEC(other.scheduled_time)-TIME_TO_SEC(:start))<5400
        AND COALESCE(other.status,'') NOT IN ('cancelled','canceled')
        AND (other.group_id=:gid OR TRIM(other.room)=:room OR TRIM(TRAILING '/' FROM other.lms_url)=:url
        OR EXISTS(SELECT 1 FROM testing_teacher_approval a JOIN testing_teacher_approval b ON a.teacher_id=b.teacher_id
            WHERE a.testing_id=:tid AND b.testing_id=other.id)) LIMIT 1""",
        tid=t["testingId"],
        day=day,
        start=start,
        gid=t["groupId"],
        room=room,
        url=url.rstrip("/") if url else None,
    ):
        raise HTTPException(409, "Группа, преподаватель или место проведения уже заняты")


@router.post("/teacher/testing/{tid}/availability")
async def validate(tid: int, data: Availability, db: Session, actor: Actor):
    t = await get_testing(db, actor, tid, teacher=True)
    await check_slot(db, t, data.date, STARTS[data.pairNumber - 1] + ":00", *data.location())
    return {"available": True}


async def change(db, actor, tid, action, data=None):
    async with db.begin():
        t = await get_testing(db, actor, tid, teacher=True, write=True)
        me = next(a for a in t["teachers"] if a["teacherId"] == actor.id)
        day, start, room, url = (t[k] for k in ("scheduledDate", "scheduledTime", "room", "lmsUrl"))
        if action == "delivery":
            new_room, new_url = data.location()
            if day and start:
                await check_slot(db, t, day, start, new_room, new_url)
            if (room, url, t["isInPerson"]) == (new_room, new_url, data.isInPerson):
                return teacher_view(t, me)
            await execute(
                db,
                "UPDATE testing SET room=:room,lms_url=:url,is_in_person=:mode WHERE id=:tid",
                room=new_room,
                url=new_url,
                mode=data.isInPerson,
                tid=tid,
            )
            await reset(db, tid)
        elif action in ("choose", "change"):
            expected = "approved" if action == "change" else "pending"
            if me["status"] != expected or bool(day) != (action == "change"):
                raise HTTPException(409, "Время или статус согласования уже изменились")
            start = STARTS[data.pairNumber - 1] + ":00"
            await check_slot(db, t, data.date, start, room, url)
            await execute(
                db,
                "UPDATE testing SET scheduled_date=:day,scheduled_time=:start,scheduled_pair=:pair WHERE id=:tid",
                day=data.date,
                start=start,
                pair=data.pairNumber,
                tid=tid,
            )
            await reset(db, tid)
        else:
            if me["status"] != "pending":
                raise HTTPException(409, "Ответ уже отправлен")
            if not day or not start:
                raise HTTPException(422, "Сначала выберите время")
            if action == "approved":
                if not (room if t["isInPerson"] else url):
                    raise HTTPException(422, "Сначала укажите аудиторию или ссылку LMS")
                await check_slot(db, t, day, start, room, url)
            elif not data.comment.strip():
                raise HTTPException(422, "Укажите причину отказа")
            await execute(
                db,
                """UPDATE testing_teacher_approval SET status=:action,comment=:comment,responded_at=UTC_TIMESTAMP(6)
                WHERE testing_id=:tid AND teacher_id=:uid""",
                tid=tid,
                uid=actor.id,
                action=action,
                comment=data.comment.strip() if data else None,
            )
        message = f"{actor.full_name}, {t['groupName']}, {t['disciplineName']}"
        if action == "rejected":
            message += f". {data.comment}"
        title = {
            "delivery": "Изменилось место проверки",
            "choose": "Выбрано время проверки",
            "change": "Изменилось время проверки",
            "approved": "Назначение согласовано",
            "rejected": "Назначение отклонено",
        }[action]
        await notify(db, tid, "testing_" + action, title, message, dep=manager(t))
        for a in t["teachers"]:
            if a["teacherId"] != actor.id and action not in ("approved", "rejected"):
                await notify(db, tid, "testing_" + action, title, message, uid=a["teacherId"])
        updated = await get_testing(db, actor, tid, teacher=True)
        return teacher_view(
            updated, next(a for a in updated["teachers"] if a["teacherId"] == actor.id)
        )


@router.put("/teacher/testing/{tid}/delivery")
async def delivery(tid: int, data: Delivery, db: Session, actor: Actor):
    return await change(db, actor, tid, "delivery", data)


@router.put("/teacher/testing/{tid}/choose-time")
async def choose(tid: int, data: Slot, db: Session, actor: Actor):
    return await change(db, actor, tid, "choose", data)


@router.put("/teacher/testing/{tid}/change-time")
async def reschedule(tid: int, data: Slot, db: Session, actor: Actor):
    return await change(db, actor, tid, "change", data)


@router.post("/teacher/testing/{tid}/approve")
async def approve(tid: int, db: Session, actor: Actor):
    return await change(db, actor, tid, "approved")


@router.post("/teacher/testing/{tid}/reject")
async def reject(tid: int, data: Rejection, db: Session, actor: Actor):
    return await change(db, actor, tid, "rejected", data)


async def notifications(db, actor, dept=False, nid=None):
    column = "recipient_department_id" if dept else "recipient_user_id"
    uid = department(actor) if dept else actor.id
    if nid is not None:
        async with db.begin():
            await one(
                db,
                f"SELECT id FROM workflow_notifications WHERE id=:id AND {column}=:uid FOR UPDATE",
                id=nid,
                uid=uid,
            )
            await execute(
                db,
                "UPDATE workflow_notifications SET read_at=COALESCE(read_at,UTC_TIMESTAMP(6)) WHERE id=:id",
                id=nid,
            )
        return
    return await rows(
        db,
        f"""SELECT id,testing_id testingId,type,title,message,created_at createdAt,read_at readAt
        FROM workflow_notifications WHERE {column}=:uid ORDER BY id DESC LIMIT 100""",
        uid=uid,
    )


@router.get("/testing/department-notifications")
async def dept_notifications(db: Session, actor: Actor):
    return await notifications(db, actor, True)


@router.put("/testing/department-notifications/{nid}/read", status_code=204)
async def dept_read(nid: int, db: Session, actor: Actor):
    await notifications(db, actor, True, nid)


@router.get("/teacher/notifications")
async def teacher_notifications(db: Session, actor: Actor):
    return await notifications(db, actor)


@router.put("/teacher/notifications/{nid}/read", status_code=204)
async def teacher_read(nid: int, db: Session, actor: Actor):
    await notifications(db, actor, nid=nid)


@router.get("/students/schedule")
async def student_schedule(db: Session, actor: Actor):
    require_role(actor, {"student"})
    return await rows(
        db,
        """SELECT t.id,g.group_number groupName,d.name disciplineName,DATE(t.scheduled_date) scheduledDate,
        TIME_FORMAT(t.scheduled_time,'%H:%i') scheduledTime,t.room,t.lms_url lmsUrl
        FROM students s JOIN study_groups g ON g.id=s.group_id JOIN testing t ON t.group_id=g.id
        JOIN disciplines d ON d.id=t.discipline_id WHERE s.user_id=:uid AND t.scheduled_date IS NOT NULL
        AND COALESCE(t.status,'') NOT IN ('cancelled','canceled')
        AND EXISTS(SELECT 1 FROM testing_teacher_approval a WHERE a.testing_id=t.id)
        AND NOT EXISTS(SELECT 1 FROM testing_teacher_approval a WHERE a.testing_id=t.id AND COALESCE(a.status,'')<>'approved')
        ORDER BY t.scheduled_date DESC,t.scheduled_time""",
        uid=actor.id,
    )
