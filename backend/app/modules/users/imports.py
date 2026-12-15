"""Explicit imports: parse and validate the whole document before persistence."""

import csv
import io

from fastapi import APIRouter, UploadFile
from pydantic import BaseModel, Field
from pydantic import ValidationError as PydanticError
from sqlalchemy import bindparam, text
from starlette.concurrency import run_in_threadpool

from app.core.exceptions import ValidationError
from app.db.queries import audit, execute, lock_plan, rows
from app.modules.users.identity import ADMIN_ROLES, MANAGER_ROLES, Actor, Session, require_role

router = APIRouter(prefix="/administration/imports", tags=["imports"])


class EmployeeRecord(BaseModel):
    external_id: str = Field(min_length=1, max_length=128)
    full_name: str = Field(min_length=1, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    position: str | None = Field(default=None, max_length=255)
    department_id: int | None = Field(default=None, gt=0)


def read_employees(filename, content):
    if len(content) > 5 * 1024 * 1024:
        raise ValidationError("Максимальный размер импорта — 5 МБ")
    if filename.lower().endswith(".csv"):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValidationError("Используйте CSV в UTF-8") from exc
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
        rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    elif filename.lower().endswith(".xlsx"):
        from openpyxl import load_workbook

        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            values = iter(workbook.active.values)
            headers = next(values)
            rows = [dict(zip(headers, row, strict=False)) for row in values if any(row)]
        finally:
            workbook.close()
    else:
        raise ValidationError("Поддерживаются CSV и XLSX")
    if not rows or len(rows) > 10000:
        raise ValidationError("Импорт должен содержать от 1 до 10000 сотрудников")
    try:
        records = [
            EmployeeRecord.model_validate(
                {key: value for key, value in row.items() if value not in ("", None)}
            )
            for row in rows
        ]
    except PydanticError as exc:
        raise ValidationError(
            "Проверьте поля external_id, full_name, email, position, department_id"
        ) from exc
    if len({record.external_id for record in records}) != len(records):
        raise ValidationError("В файле повторяются табельные номера")
    return records


@router.get("")
async def import_logs(db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    return await rows(
        db,
        """SELECT id, created_at started_at, actor_name,
        new_state records_processed, reason, action FROM audit_logs
        WHERE action IN ('employees.import', 'employees.import.failed') ORDER BY id DESC LIMIT 100""",
    )


@router.post("/employees")
async def import_employees(
    file: UploadFile, db: Session, actor: Actor, deactivate_missing: bool = False
):
    require_role(actor, ADMIN_ROLES if deactivate_missing else MANAGER_ROLES)
    try:
        content = await file.read(5 * 1024 * 1024 + 1)
        try:
            records = await run_in_threadpool(read_employees, file.filename or "", content)
        except ValidationError:
            raise
        except Exception as exc:
            raise ValidationError("Не удалось прочитать файл") from exc
        imported = {r.external_id for r in records}
        if deactivate_missing and actor.external_id not in imported:
            raise ValidationError("Полный импорт должен содержать текущего администратора")
        async with db.begin():
            await lock_plan(db)
            departments = {
                r["id"]: r["faculty_id"]
                for r in await rows(db, "SELECT id,faculty_id FROM departments")
            }
            existing = await rows(
                db, "SELECT id,external_id FROM users WHERE external_id IS NOT NULL FOR UPDATE"
            )
            users = {u["external_id"]: u["id"] for u in existing}
            if len(users) != len(existing):
                raise ValidationError("В справочнике повторяются внешние идентификаторы")
            insert, update = [], []
            for item in records:
                if item.department_id and item.department_id not in departments:
                    raise ValidationError("Файл содержит неизвестные подразделения")
                data = dict(
                    external_id=item.external_id,
                    name=item.full_name,
                    email=item.email,
                    department=item.department_id,
                    faculty=departments.get(item.department_id),
                )
                if item.external_id in users:
                    update.append(dict(data, uid=users[item.external_id]))
                else:
                    insert.append(data)
            if insert:
                await db.execute(
                    text("""INSERT INTO users(external_id,name,email,department_id,faculty_id)
                    VALUES(:external_id,:name,:email,:department,:faculty)"""),
                    insert,
                )
            if update:
                await db.execute(
                    text("""UPDATE users SET name=:name, email=COALESCE(:email,email),
                    department_id=COALESCE(:department,department_id),
                    faculty_id=IF(:department IS NULL,faculty_id,:faculty) WHERE id=:uid"""),
                    update,
                )
            missing = [uid for key, uid in users.items() if key not in imported]
            if deactivate_missing and missing:
                inactive = await rows(db, "SELECT id FROM statuses WHERE status_name='Неактивен'")
                sid = (
                    inactive[0]["id"]
                    if inactive
                    else (
                        await execute(db, "INSERT INTO statuses(status_name) VALUES('Неактивен')")
                    ).lastrowid
                )
                await db.execute(
                    text("UPDATE users SET status_id=:sid WHERE id IN :ids").bindparams(
                        bindparam("ids", expanding=True)
                    ),
                    dict(sid=sid, ids=missing),
                )
            await audit(
                db, actor, "employees.import", "users", actor.id, following=str(len(records))
            )
        return {"status": "SUCCESS", "records_processed": len(records)}
    except ValidationError as exc:
        async with db.begin():
            await audit(db, actor, "employees.import.failed", "users", actor.id, reason=str(exc))
        raise
