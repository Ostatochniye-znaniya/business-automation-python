from datetime import date

from fastapi import APIRouter, Depends, HTTPException

from app.api.common import latest, manager, page, record, staff
from app.db.queries import execute, one, rows
from app.modules.departments.units import department_id as chair_id
from app.modules.departments.units import department_key
from app.modules.users.auth_router import ROLES
from app.modules.users.identity import ROLE_NAMES, Actor, Session, require_role, role_code
from app.modules.users.schemas import AccessDecision, AccessRequestCreate, UserCreate

router = APIRouter()
LABELS = {v: ROLE_NAMES[k] for k, v in ROLES.items()}


async def people(db):
    result = {}
    for r in await rows(
        db,
        """SELECT u.id,u.name full_name,u.email,u.external_id,u.department_id,u.faculty_id,
        r.role_name,st.status_name FROM users u LEFT JOIN statuses st ON st.id=u.status_id
        LEFT JOIN user_role ur ON ur.user_id=u.id LEFT JOIN roles r ON r.id=ur.role_id
        WHERE NOT EXISTS(SELECT 1 FROM students s WHERE s.user_id=u.id) OR ur.id IS NOT NULL
        ORDER BY u.id,ur.id""",
    ):
        role = ROLES.get(role_code(r.pop("role_name") or ""), "GUEST")
        if r["id"] in result and result[r["id"]]["role"] != "GUEST":
            continue
        active = (r.pop("status_name") or "").casefold() in {"", "active", "активен"}
        if role in {"DEPARTMENT_HEAD", "DEPARTMENT_RESPONSIBLE"}:
            r["department_id"] = r["faculty_id"]
        elif r["department_id"]:
            r["department_id"] = department_key(r["department_id"])
        result[r["id"]] = dict(r, role=role, position=None, is_active=active)
    positions = await latest(db, "py.user.save")
    for r in result.values():
        r["position"] = positions.get(r["id"], {}).get("position")
    return list(result.values())


def admin_directory(actor: Actor):
    manager(actor)


@router.get("/users")
@router.get("/administration/users", dependencies=[Depends(admin_directory)])
async def users(
    db: Session,
    actor: Actor,
    offset: int = 0,
    limit: int = 100,
    search: str = "",
    role: str = "",
    department_id: int | None = None,
    is_active: bool | None = None,
):
    staff(actor)
    data = await people(db)
    if not actor.has_role({"admin", "lpr"}):
        data = [
            dict(
                id=r["id"],
                full_name=r["full_name"],
                role=r["role"],
                department_id=r["department_id"],
                is_active=True,
            )
            for r in data
            if r["role"] == "TEACHER" and r["is_active"]
        ]
    term = search.casefold().strip()
    if term:
        data = [
            r
            for r in data
            if term in f"{r.get('full_name') or ''} {r.get('email') or ''}".casefold()
        ]
    if role:
        data = [r for r in data if r["role"].casefold() == role.casefold()]
    if department_id is not None:
        data = [r for r in data if r["department_id"] == department_id]
    if is_active is not None:
        data = [r for r in data if bool(r["is_active"]) is is_active]
    return page(data, offset, limit)


@router.get("/workflow/testing/{tid}/eligible-teachers")
async def teachers(tid: int, db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    from app.modules.testing.service import check, scope

    scope(actor, await check(db, actor, tid=tid))
    return page(
        [
            dict(
                id=r["id"],
                full_name=r["full_name"],
                role=r["role"],
                department_id=r["department_id"],
            )
            for r in await people(db)
            if r["role"] == "TEACHER" and r["is_active"]
        ],
        offset,
        limit,
    )


async def reference(db, table, column, value):
    found = await rows(db, f"SELECT id FROM {table} WHERE {column}=:n", n=value)
    if found:
        return found[0]["id"]
    return (await execute(db, f"INSERT INTO {table}({column}) VALUES(:n)", n=value)).lastrowid


async def set_role(db, actor, uid, role):
    if role == "CHAIR_RESPONSIBLE":
        user = await one(db, "SELECT department_id FROM users WHERE id=:i FOR UPDATE", i=uid)
        if not user["department_id"]:
            raise HTTPException(422, "Сначала выберите кафедру в карточке сотрудника")
    old = await rows(
        db,
        "SELECT role_name FROM user_role u JOIN roles r ON r.id=u.role_id WHERE user_id=:i FOR UPDATE",
        i=uid,
    )
    if len(old) > 1:
        raise HTTPException(409, "Несколько ролей. Измените их в общем справочнике")
    prev = old[0]["role_name"] if old else LABELS["GUEST"]
    if old and ROLES.get(role_code(prev)) == role:
        return
    rid = await reference(db, "roles", "role_name", LABELS[role])
    await execute(db, "DELETE FROM user_role WHERE user_id=:i", i=uid)
    await execute(db, "INSERT INTO user_role(user_id,role_id) VALUES(:i,:r)", i=uid, r=rid)
    await execute(
        db,
        """INSERT INTO user_role_changes(user_id,previous_roles,new_roles,changed_by_name,changed_by_user_id,changed_at)
      VALUES(:i,:p,:r,:name,:a,UTC_TIMESTAMP(6))""",
        i=uid,
        p=prev,
        r=LABELS[role],
        name=actor.full_name,
        a=actor.id,
    )


@router.post("/administration/users")
@router.put("/administration/users/{uid}")
async def save(data: UserCreate, db: Session, actor: Actor, uid: int | None = None):
    require_role(actor, {"admin"})
    if uid == actor.id and (not data.is_active or data.role != "ADMIN"):
        raise HTTPException(409, "Нельзя отключить свой доступ")
    dep = data.department_id
    if chair_id(dep) is not None:
        dep = chair_id(dep)
        fac = (await one(db, "SELECT faculty_id FROM departments WHERE id=:i", i=dep))["faculty_id"]
    else:
        fac, dep = dep, None
    status = await reference(
        db, "statuses", "status_name", "Активен" if data.is_active else "Неактивен"
    )
    params = dict(n=data.full_name, e=data.email, x=data.external_id, d=dep, f=fac, s=status)
    if uid:
        await one(db, "SELECT id FROM users WHERE id=:i FOR UPDATE", i=uid)
        await execute(
            db,
            "UPDATE users SET name=:n,email=:e,external_id=:x,department_id=:d,faculty_id=:f,status_id=:s WHERE id=:i",
            i=uid,
            **params,
        )
    else:
        uid = (
            await execute(
                db,
                "INSERT INTO users(name,email,external_id,department_id,faculty_id,status_id) VALUES(:n,:e,:x,:d,:f,:s)",
                **params,
            )
        ).lastrowid
    await set_role(db, actor, uid, data.role)
    await record(db, actor, "py.user.save", "user", uid, dict(position=data.position))
    await db.commit()
    return dict(id=uid, **data.model_dump())


@router.get("/administration/users/{uid}/role-history")
async def role_history(uid: int, db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    manager(actor)
    await one(db, "SELECT id FROM users WHERE id=:uid", uid=uid)
    data = await rows(
        db,
        "SELECT id,changed_by_user_id actor_id,changed_at created_at,changed_by_name actor_name,previous_roles previous_role,new_roles new_role FROM user_role_changes WHERE user_id=:i ORDER BY id DESC",
        i=uid,
    )
    for r in data:
        for k in ("previous_role", "new_role"):
            r[k] = ROLES.get(role_code(r[k] or ""), "GUEST")
    return page(data, offset, limit)


@router.get("/administration/audit")
async def audit(
    db: Session,
    actor: Actor,
    offset: int = 0,
    limit: int = 100,
    action: str = "",
    actor_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
):
    manager(actor)
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Проверьте диапазон дат")
    return page(
        await rows(
            db,
            """SELECT id,actor_user_id actor_id,action,entity_id,created_at FROM audit_logs WHERE
        (:a='' OR action=:a) AND (:u IS NULL OR actor_user_id=:u) AND (:start IS NULL OR created_at>=:start)
        AND (:end IS NULL OR created_at<DATE_ADD(:end,INTERVAL 1 DAY)) ORDER BY id DESC""",
            a=action,
            u=actor_id,
            start=date_from,
            end=date_to,
        ),
        offset,
        limit,
    )


@router.post("/administration/access-requests")
async def request_access(data: AccessRequestCreate, db: Session, actor: Actor):
    require_role(actor, {"guest"})
    rid = (
        await execute(
            db,
            """INSERT INTO employee_rigths_requests(user_id,full_name,job_name,job_start,is_active,category_name,created_at,updated_at)
        VALUES(:u,:n,:role,CURDATE(),1,'python_access_request',UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))""",
            u=actor.id,
            n=actor.full_name,
            role=LABELS[data.requested_role],
        )
    ).lastrowid
    await record(
        db, actor, "py.request", "request", rid, dict(reason=data.reason, status="PENDING")
    )
    await db.commit()
    return dict(id=rid)


@router.get("/administration/access-requests")
async def requests(db: Session, actor: Actor, offset: int = 0, limit: int = 100):
    manager(actor)
    states = await latest(db, "py.request")
    data = await rows(
        db, "SELECT id,user_id,job_name FROM employee_rigths_requests ORDER BY id DESC"
    )
    return page(
        [
            dict(
                r,
                requested_role=ROLES.get(role_code(r["job_name"] or ""), "GUEST"),
                **states[r["id"]],
            )
            for r in data
            if r["id"] in states
        ],
        offset,
        limit,
    )


@router.put("/administration/access-requests/{rid}")
async def decide(rid: int, data: AccessDecision, db: Session, actor: Actor):
    require_role(actor, {"admin"})
    r = await one(
        db, "SELECT * FROM employee_rigths_requests WHERE id=:i AND is_active=1 FOR UPDATE", i=rid
    )
    state = (await latest(db, "py.request")).get(rid)
    if not state or state["status"] != "PENDING":
        raise HTTPException(409, "Заявка недоступна")
    if data.approved:
        await set_role(db, actor, r["user_id"], ROLES[role_code(r["job_name"])])
    state["status"] = "APPROVED" if data.approved else "REJECTED"
    await execute(
        db,
        "UPDATE employee_rigths_requests SET is_active=0,updated_at=UTC_TIMESTAMP(6) WHERE id=:i",
        i=rid,
    )
    await record(db, actor, "py.request", "request", rid, state)
    await db.commit()
    return state
