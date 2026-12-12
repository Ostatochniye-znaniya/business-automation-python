from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.db.queries import audit, ensure_open, execute, lock_plan, one, rows, semester_label
from app.modules.reports.documents import csv_bytes
from app.modules.reports.router import download, options
from app.modules.testing.router import STARTS, check_slot, reset
from app.modules.users.dependencies import ADMIN_ROLES, MANAGER_ROLES, Actor, Session, require_role
from app.modules.users.router import UserRolesSave, replace_roles

router = APIRouter(tags=["administration"])
STATUSES = dict(
    active="Активен", blocked="Заблокирован", inactive="Неактивен", pending="Ожидает подтверждения"
)
APPROVAL = dict(
    not_assigned="Не назначено",
    pending="На согласовании",
    approved="Согласовано",
    rejected="Отклонено",
    expired="Срок истёк",
)
STAGES = dict(
    not_assigned="Преподаватели не назначены",
    time_selection="Выбор времени",
    approval="Согласование времени",
    approved="Время согласовано",
    report_review="Отчёт на проверке",
    report_signed="Отчёт подписан",
    paper_submitted="Бумажный отчёт сдан",
)
REPORTS = dict(
    not_submitted="Не сдан",
    electronic_submitted="Электронный сдан",
    rejected="На доработке",
    signed="Подписан",
    paper_submitted="Бумажный сдан",
)


def filter_items(request, items, keys):
    q = request.query_params
    try:
        index, size = int(q.get("page", 1)), int(q.get("pageSize", 25))
        if (
            q.get("dateFrom")
            and q.get("dateTo")
            and date.fromisoformat(q["dateFrom"]) > date.fromisoformat(q["dateTo"])
        ):
            raise HTTPException(422, "Дата начала позже даты окончания")
        if index < 1 or not 1 <= size <= 200:
            raise ValueError
    except ValueError as exc:
        raise HTTPException(422, "Проверьте параметры страницы") from exc

    def matches(r):
        if (
            q.get("search")
            and q["search"].casefold() not in " ".join(map(str, r.values())).casefold()
        ):
            return False
        if "timestamp" in r:
            day = (r["timestamp"] + timedelta(hours=3)).date().isoformat()
            if day < q.get("dateFrom", "") or day > (q.get("dateTo") or "9999-12-31"):
                return False
        for key in keys:
            if q.get(key):
                values = q[key].split(",")
                if key == "roleId":
                    if not any(str(role["id"]) in values for role in r["roles"]):
                        return False
                elif str(r[key]) not in values:
                    return False
        return True

    return [r for r in items if matches(r)], index, size


def page(request, items, keys, count=None):
    filtered, index, size = filter_items(request, items, keys)
    result = dict(
        page=index,
        pageSize=size,
        total=len(filtered),
        items=filtered[(index - 1) * size : index * size],
    )
    if count:
        key, labels = count
        result[key + "Counts"] = [
            dict(**item, count=sum(r[key] == item["value"] for r in filtered))
            for item in options(labels)
        ]
    return result


async def directory(db):
    return dict(
        departments=options(
            {r["id"]: r["name"] for r in await rows(db, "SELECT id,name FROM departments")}
        ),
        faculties=options(
            {r["id"]: r["faculty_name"] for r in await rows(db, "SELECT * FROM faculties")}
        ),
    )


@router.get("/users/filters")
async def user_filters(db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    return dict(
        **await directory(db),
        statuses=options(STATUSES) if actor.has_role(ADMIN_ROLES) else [],
        roles=options({r["id"]: r["role_name"] for r in await rows(db, "SELECT * FROM roles")}),
    )


async def profiles(db, uid=None):
    users = {}
    for r in await rows(
        db,
        """SELECT u.id,u.name,u.email,u.department_id departmentId,d.name department,u.faculty_id facultyId,
        f.faculty_name faculty,s.status_name statusLabel,u.last_login_at lastLoginAt,r.id rid,r.role_name roleName
        FROM users u LEFT JOIN departments d ON d.id=u.department_id LEFT JOIN faculties f ON f.id=u.faculty_id
        LEFT JOIN statuses s ON s.id=u.status_id LEFT JOIN user_role ur ON ur.user_id=u.id LEFT JOIN roles r ON r.id=ur.role_id
        WHERE :uid IS NULL OR u.id=:uid ORDER BY u.id DESC,ur.id""",
        uid=uid,
    ):
        rid, name = r.pop("rid"), r.pop("roleName")
        u = users.setdefault(r["id"], dict(**r, roles=[]))
        if rid:
            u["roles"].append(dict(id=rid, name=name))
    for u in users.values():
        u["role"] = ", ".join(r["name"] for r in u["roles"]) or "Гость"
        u["statusLabel"] = u["statusLabel"] or STATUSES["active"]
        u["status"] = next((k for k, v in STATUSES.items() if v == u["statusLabel"]), "inactive")
    return list(users.values())


async def directory_items(db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    data = await profiles(db)
    if not actor.has_role(ADMIN_ROLES):
        for row in data:
            for field in ("status", "statusLabel", "lastLoginAt"):
                row.pop(field)
    return data


USER_FILTERS = ["roleId", "facultyId", "departmentId"]


@router.get("/users")
async def users(request: Request, db: Session, actor: Actor):
    items = await directory_items(db, actor)
    if actor.has_role(ADMIN_ROLES):
        return page(request, items, [*USER_FILTERS, "status"], ("status", STATUSES))
    return page(request, items, USER_FILTERS)


@router.get("/users/export")
async def export_directory(request: Request, db: Session, actor: Actor):
    items = await directory_items(db, actor)
    keys = [*USER_FILTERS, "status"] if actor.has_role(ADMIN_ROLES) else USER_FILTERS
    filtered, _, _ = filter_items(request, items, keys)
    return download(
        csv_bytes(
            ["ID", "ФИО", "Email", "Факультет", "Кафедра", "Роли"],
            [
                [u[key] for key in ("id", "name", "email", "faculty", "department", "role")]
                for u in filtered
            ],
        ),
        "users.csv",
        "text/csv",
    )


class NewUser(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=255)
    departmentId: int | None = None
    facultyId: int | None = None
    roleId: int | None = None


@router.post("/admin/users")
async def add(data: NewUser, db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    async with db.begin():
        if data.departmentId:
            d = await one(
                db, "SELECT faculty_id FROM departments WHERE id=:id", id=data.departmentId
            )
            if data.facultyId and data.facultyId != d["faculty_id"]:
                raise HTTPException(422, "Кафедра другого факультета")
            data.facultyId = d["faculty_id"]
        uid = (
            await execute(
                db,
                """INSERT INTO users(name,email,department_id,faculty_id)
            VALUES(:name,:email,:departmentId,:facultyId)""",
                **data.model_dump(),
            )
        ).lastrowid
        if data.roleId:
            await execute(
                db,
                "INSERT INTO user_role(user_id,role_id) VALUES(:uid,:role)",
                uid=uid,
                role=data.roleId,
            )
        await audit(db, actor, "user.create", "user", uid, following=data.name)
        return (await profiles(db, uid))[0]


class Role(BaseModel):
    roleId: int = Field(gt=0)
    reason: str | None = Field(default=None, max_length=1000)


@router.post("/access-requests")
async def request_access(data: Role, db: Session, actor: Actor):
    require_role(actor, {"guest"})
    async with db.begin():
        await one(db, "SELECT id FROM users WHERE id=:id FOR UPDATE", id=actor.id)
        role = await one(db, "SELECT role_name FROM roles WHERE id=:id", id=data.roleId)
        await execute(
            db,
            """UPDATE employee_rigths_requests SET is_active=0,updated_at=UTC_TIMESTAMP(6)
            WHERE user_id=:uid AND is_active=1 AND category_name='python_access_request'""",
            uid=actor.id,
        )
        await execute(
            db,
            """INSERT INTO employee_rigths_requests(category_name,full_name,job_name,job_start,is_active,updated_at,created_at,user_id)
            VALUES('python_access_request',:name,:role,CURRENT_DATE,1,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6),:uid)""",
            name=actor.full_name,
            role=role["role_name"],
            uid=actor.id,
        )
        await audit(db, actor, "access.request", "user", actor.id, following=role["role_name"])
    return {"success": True}


class Status(BaseModel):
    status: Literal["blocked", "active"]
    reason: str | None = Field(default=None, max_length=1000)


@router.patch("/admin/users/{uid}/status")
async def status(uid: int, data: Status, db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    if uid == actor.id:
        raise HTTPException(409, "Нельзя менять свой статус")
    async with db.begin():
        old = await one(db, "SELECT status_id FROM users WHERE id=:id FOR UPDATE", id=uid)
        name = STATUSES[data.status]
        found = await rows(db, "SELECT id FROM statuses WHERE status_name=:name", name=name)
        sid = (
            found[0]["id"]
            if found
            else (
                await execute(db, "INSERT INTO statuses(status_name) VALUES(:name)", name=name)
            ).lastrowid
        )
        await execute(db, "UPDATE users SET status_id=:sid WHERE id=:uid", sid=sid, uid=uid)
        await audit(db, actor, "user.status", "user", uid, str(old["status_id"]), name, data.reason)
        return (await profiles(db, uid))[0]


class Settings(BaseModel):
    supportEmail: str | None = Field(default=None, max_length=255)
    supportPhone: str | None = Field(default=None, max_length=32)
    welcomeText: str | None = Field(default=None, max_length=10000)
    accessRequestInstructions: str | None = Field(default=None, max_length=10000)
    notificationTemplate: str | None = Field(default=None, max_length=10000)


@router.get("/admin/settings")
async def settings(db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    data = await rows(
        db,
        """SELECT support_email supportEmail,support_phone supportPhone,welcome_text welcomeText,
        access_request_instructions accessRequestInstructions,notification_template notificationTemplate,
        updated_at updatedAt,updated_by_name updatedBy FROM system_settings WHERE id=1""",
    )
    return data[0] if data else dict(**Settings().model_dump(), updatedAt=None, updatedBy=None)


@router.put("/admin/settings")
async def save_settings(data: Settings, db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    async with db.begin():
        await execute(
            db,
            """INSERT INTO system_settings(id,support_email,support_phone,welcome_text,access_request_instructions,
            notification_template,updated_at,updated_by_user_id,updated_by_name)
            VALUES(1,:supportEmail,:supportPhone,:welcomeText,:accessRequestInstructions,:notificationTemplate,UTC_TIMESTAMP(6),:uid,:name)
            ON DUPLICATE KEY UPDATE support_email=:supportEmail,support_phone=:supportPhone,welcome_text=:welcomeText,
            access_request_instructions=:accessRequestInstructions,notification_template=:notificationTemplate,
            updated_at=UTC_TIMESTAMP(6),updated_by_user_id=:uid,updated_by_name=:name""",
            uid=actor.id,
            name=actor.full_name,
            **data.model_dump(),
        )
        await audit(db, actor, "settings.update", "settings", 1)
        return await settings(db, actor)


@router.get("/admin/audit-logs/filters")
async def audit_filters(db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    data = await rows(
        db,
        "SELECT DISTINCT actor_user_id uid,actor_name name,action,entity_type entity FROM audit_logs",
    )
    return dict(
        users=options({r["uid"]: r["name"] for r in data}),
        actions=options({r["action"]: r["action"] for r in data}),
        entityTypes=options({r["entity"]: r["entity"] for r in data}),
    )


@router.get("/admin/audit-logs")
async def audits(request: Request, db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    items = await rows(
        db,
        """SELECT id,created_at timestamp,actor_user_id userId,actor_name user,actor_role role,action,action actionLabel,
        entity_type entityType,entity_type entityTypeLabel,entity_id entityId,entity_label entity,previous_state previousState,
        new_state newState,reason,ip_address ipAddress FROM audit_logs ORDER BY id DESC""",
    )
    return page(request, items, ["userId", "action", "entityType", "entityId"])


TECH = """SELECT id,created_at timestamp,level,service,category,message,trace_id traceId,request_method requestMethod,
    request_path requestPath,details IS NOT NULL hasDetails """


@router.get("/admin/tech-logs/filters")
async def tech_filters(db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    data = await rows(db, "SELECT DISTINCT level,service FROM system_logs")
    return dict(
        levels=options({r["level"]: r["level"] for r in data}),
        services=options({r["service"]: r["service"] for r in data}),
    )


@router.get("/admin/tech-logs")
async def tech(request: Request, db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    items = await rows(db, TECH + " FROM system_logs ORDER BY id DESC")
    return page(
        request,
        items,
        ["level", "service", "traceId"],
        ("level", {r["level"]: r["level"] for r in items}),
    )


@router.get("/admin/tech-logs/{lid}")
async def log(lid: int, db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    return await one(db, TECH + ",details FROM system_logs WHERE id=:id", id=lid)


@router.get("/admin/processes/filters")
async def process_filters(db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    return dict(
        **await directory(db),
        approvalStatuses=options(APPROVAL),
        stages=options(STAGES),
        reportStatuses=options(REPORTS),
        semesters=options(
            {
                s["id"]: semester_label(s["semester_year"], s["semester_part"])
                for s in await rows(db, "SELECT * FROM semesters")
            }
        ),
    )


async def processes(db, tid=None):
    items = await rows(
        db,
        """SELECT t.id,t.group_id groupId,t.semester_id semesterId,t.report_id reportId,g.group_number groupName,
        d.name disciplineName,dep.id departmentId,dep.faculty_id facultyId,dep.name departmentName,
        t.selection_period_start periodStart,t.selection_period_end periodEnd,DATE(t.scheduled_date) scheduledDate,
        TIME_FORMAT(t.scheduled_time,'%H:%i') scheduledTime,t.room,t.lms_url lmsUrl,r.file_path IS NOT NULL uploaded,
        r.status report,r.done_in_paper_form paper FROM testing t JOIN study_groups g ON g.id=t.group_id
        LEFT JOIN disciplines d ON d.id=t.discipline_id LEFT JOIN departments dep ON dep.id=d.department_id
        LEFT JOIN reports r ON r.id=t.report_id WHERE :tid IS NULL OR t.id=:tid ORDER BY t.id DESC""",
        tid=tid,
    )
    approvals = {}
    for a in await rows(
        db,
        """SELECT a.testing_id tid,a.status,u.name FROM testing_teacher_approval a JOIN users u ON u.id=a.teacher_id
        WHERE :tid IS NULL OR a.testing_id=:tid""",
        tid=tid,
    ):
        approvals.setdefault(a["tid"], []).append(a)
    for r in items:
        teachers = approvals.get(r["id"], [])
        votes = {t["status"] for t in teachers}
        approval = "pending"
        if not votes or not r["periodStart"] or not r["periodEnd"]:
            approval = "not_assigned"
        elif "rejected" in votes:
            approval = "rejected"
        elif votes == {"approved"}:
            approval = "approved"
        elif r["periodEnd"] < datetime.now(timezone(timedelta(hours=3))).date():
            approval = "expired"
        report = "not_submitted"
        if r["uploaded"]:
            report = {
                "Signed": "paper_submitted" if r["paper"] else "signed",
                "Rejected": "rejected",
            }.get(r["report"], "electronic_submitted")
        stage = "approval"
        if approval == "not_assigned":
            stage = approval
        elif not r["scheduledDate"] or not r["scheduledTime"]:
            stage = "time_selection"
        elif approval == "approved":
            stage = {
                "paper_submitted": "paper_submitted",
                "signed": "report_signed",
                "electronic_submitted": "report_review",
            }.get(report, "approved")
        r.update(
            teacherNames=", ".join(t["name"] or "" for t in teachers),
            approvalStatus=approval,
            approvalStatusLabel=APPROVAL[approval],
            stage=stage,
            stageLabel=STAGES[stage],
            reportStatus=report,
            reportStatusLabel=REPORTS[report],
            isLocked=stage in ("report_signed", "paper_submitted"),
        )
    return items


@router.get("/admin/processes")
async def process_list(request: Request, db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    return page(
        request,
        await processes(db),
        ["semesterId", "facultyId", "departmentId", "approvalStatus", "reportStatus", "stage"],
        ("approvalStatus", APPROVAL),
    )


class Reschedule(BaseModel):
    date: date
    time: time
    reason: str = Field(min_length=1, max_length=1000)


class Rollback(BaseModel):
    comment: str = Field(min_length=1, max_length=1000)


async def modify(db, actor, tid, data):
    require_role(actor, ADMIN_ROLES)
    async with db.begin():
        await lock_plan(db)
        await one(db, "SELECT id FROM testing WHERE id=:id FOR UPDATE", id=tid)
        item = (await processes(db, tid))[0]
        await ensure_open(db, item["semesterId"])
        stage = item["stage"]
        rid = item["reportId"]
        if isinstance(data, Reschedule):
            action = "reschedule"
            reason = data.reason.strip()
            if item["approvalStatus"] != "approved":
                raise HTTPException(409, "Перенос доступен после согласования")
            start = data.time.strftime("%H:%M")
            if item["scheduledDate"] == data.date and start == item["scheduledTime"]:
                raise HTTPException(422, "Укажите новое время")
            await check_slot(
                db,
                dict(**item, testingId=tid),
                data.date,
                start + ":00",
                item["room"],
                item["lmsUrl"],
            )
            await execute(
                db,
                "UPDATE testing SET scheduled_date=:day,scheduled_time=:start,scheduled_pair=:pair WHERE id=:id",
                day=data.date,
                start=start + ":00",
                pair=STARTS.index(start) + 1 if start in STARTS else None,
                id=tid,
            )
        else:
            action = "rollback"
            reason = data.comment.strip()
            if stage == "paper_submitted":
                await execute(
                    db, "UPDATE reports SET done_in_paper_form=0,all_done=0 WHERE id=:rid", rid=rid
                )
            elif stage == "report_signed":
                await execute(
                    db,
                    """UPDATE reports SET status='Pending',review_comment=NULL,reviewed_at=NULL,reviewed_by_user_id=NULL,
                    done_in_electronic_form=0,done_in_paper_form=NULL,all_done=0 WHERE id=:rid""",
                    rid=rid,
                )
            elif stage == "report_review":
                await execute(
                    db,
                    """UPDATE reports SET status='Rejected',review_comment=:why,reviewed_at=UTC_TIMESTAMP(6),
                    reviewed_by_user_id=:uid WHERE id=:rid""",
                    rid=rid,
                    why=reason,
                    uid=actor.id,
                )
            elif stage in ("approved", "approval"):
                await reset(db, tid)
                if stage == "approval":
                    await execute(
                        db,
                        "UPDATE testing SET scheduled_date=NULL,scheduled_time=NULL,scheduled_pair=NULL WHERE id=:id",
                        id=tid,
                    )
            else:
                raise HTTPException(409, "Откат недоступен")
        if not reason:
            raise HTTPException(422, "Укажите причину")
        updated = (await processes(db, tid))[0]

        def describe(r):
            return f"{r['stage']} {r['scheduledDate']} {r['scheduledTime']}"

        await execute(
            db,
            """INSERT INTO testing_changes(testing_id,action,previous_value,new_value,reason,changed_by_user_id,changed_by_name,changed_at)
            VALUES(:id,:act,:old,:new,:why,:uid,:name,UTC_TIMESTAMP(6))""",
            id=tid,
            act=action,
            old=describe(item),
            new=describe(updated),
            why=reason,
            uid=actor.id,
            name=actor.full_name,
        )
        await audit(
            db,
            actor,
            "process." + action,
            "testing",
            tid,
            describe(item),
            describe(updated),
            reason,
        )
        return updated


@router.post("/admin/processes/{tid}/reschedule")
async def reschedule(tid: int, data: Reschedule, db: Session, actor: Actor):
    return await modify(db, actor, tid, data)


@router.post("/admin/processes/{tid}/rollback")
async def rollback(tid: int, data: Rollback, db: Session, actor: Actor):
    return await modify(db, actor, tid, data)


@router.get("/admin/access-requests")
async def access_requests(request: Request, db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    items = await rows(
        db,
        """SELECT a.id,a.user_id userId,a.full_name name,u.email,a.job_name requestedRole,
                  a.created_at createdAt
           FROM employee_rigths_requests a JOIN users u ON u.id=a.user_id
           WHERE a.is_active=1 AND a.category_name='python_access_request'
           ORDER BY a.created_at DESC,a.id DESC""",
    )
    return page(request, items, [])


class AccessDecision(BaseModel):
    approved: bool
    reason: str | None = Field(default=None, max_length=1000)


@router.post("/admin/access-requests/{request_id}/decision")
async def decide_access(request_id: int, data: AccessDecision, db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    reason = (data.reason or "").strip() or None
    if not data.approved and not reason:
        raise HTTPException(422, "Укажите причину отказа")
    async with db.begin():
        target = await one(
            db,
            """SELECT user_id FROM employee_rigths_requests
                   WHERE id=:id AND category_name='python_access_request'""",
            id=request_id,
        )
        user = await one(
            db,
            """SELECT u.id,s.status_name FROM users u LEFT JOIN statuses s ON s.id=u.status_id
               WHERE u.id=:uid FOR UPDATE OF u""",
            uid=target["user_id"],
        )
        record = await one(
            db,
            """SELECT job_name,is_active FROM employee_rigths_requests
               WHERE id=:id FOR UPDATE""",
            id=request_id,
        )
        if not record["is_active"]:
            raise HTTPException(409, "Заявка уже обработана")
        if data.approved:
            if user["status_name"] not in (None, STATUSES["active"], STATUSES["pending"]):
                raise HTTPException(409, "Учётная запись отключена")
            matches = await rows(
                db, "SELECT id FROM roles WHERE role_name=:name", name=record["job_name"]
            )
            if len(matches) != 1:
                raise HTTPException(409, "Запрошенная роль отсутствует или переименована")
            existing = await rows(
                db,
                "SELECT role_id FROM user_role WHERE user_id=:uid AND role_id IS NOT NULL",
                uid=user["id"],
            )
            await replace_roles(
                UserRolesSave(
                    userId=user["id"],
                    roleIds=list({matches[0]["id"], *(r["role_id"] for r in existing)}),
                    reason=reason,
                ),
                db,
                actor,
            )
            if user["status_name"] == STATUSES["pending"]:
                await execute(db, "UPDATE users SET status_id=NULL WHERE id=:uid", uid=user["id"])
        await execute(
            db,
            """UPDATE employee_rigths_requests SET is_active=0,updated_at=UTC_TIMESTAMP(6)
                   WHERE id=:id""",
            id=request_id,
        )
        await audit(
            db,
            actor,
            "access.decision",
            "access_request",
            request_id,
            following="approved" if data.approved else "rejected",
            reason=reason,
        )
    return {"approved": data.approved}


@router.get("/admin/users/{uid}/role-history")
async def role_history(uid: int, db: Session, actor: Actor):
    require_role(actor, ADMIN_ROLES)
    await one(db, "SELECT id FROM users WHERE id=:uid", uid=uid)
    return await rows(
        db,
        """SELECT id,previous_roles,new_roles,reason,changed_by_name,changed_at
        FROM user_role_changes WHERE user_id=:uid ORDER BY id DESC""",
        uid=uid,
    )
