import io
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from pypdf import PdfReader
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db.queries import execute
from app.modules.reports import router as documents


@pytest.fixture
async def schedule_db(monkeypatch):
    monkeypatch.setattr(documents, "checks", AsyncMock(return_value=[]))
    engine = create_async_engine("sqlite+aiosqlite://")
    async with AsyncSession(engine) as db:
        for sql in (
            "CREATE TABLE faculties (id INTEGER, faculty_name TEXT)",
            "CREATE TABLE users (id INTEGER, name TEXT, faculty_id INTEGER, status_id INTEGER)",
            "CREATE TABLE statuses (id INTEGER, status_name TEXT)",
            "CREATE TABLE roles (id INTEGER, role_name TEXT)",
            "CREATE TABLE user_role (user_id INTEGER, role_id INTEGER)",
            "INSERT INTO faculties VALUES (1,'Факультет права'),(2,'Институт наук'),(3,'Физфак')",
            "INSERT INTO statuses VALUES (1,'Активен'),(2,'Отключён')",
            "INSERT INTO roles VALUES (1,'Руководитель факультета / института'),(2,'hod'),(3,'rod')",
            """INSERT INTO users VALUES (1,'Иванов И.И.',1,1),(2,'Петров П.П.',2,NULL),
               (3,'Сидоров С.С.',3,2),(4,'   ',3,1),(5,'Орлов О.О.',3,1)""",
            "INSERT INTO user_role VALUES (1,1),(2,3),(3,1),(4,1),(5,2)",
        ):
            await execute(db, sql)
        yield db
    await engine.dispose()


@pytest.mark.parametrize(
    "faculty_id, position, head, other",
    [(1, "Декан", "Иванов И.И.", "Петров"), (2, "Директор института", "Петров П.П.", "Иванов")],
)
async def test_schedule_signatory(schedule_db, faculty_id, position, head, other):
    response = await documents.schedule(1, schedule_db, None, faculty_id)
    pdf = PdfReader(io.BytesIO(response.body))
    text = " ".join(page.extract_text() for page in pdf.pages)
    assert position in text
    assert head in text
    assert other not in text


async def test_schedule_missing_signatory(schedule_db):
    with pytest.raises(HTTPException) as error:
        await documents.schedule(1, schedule_db, None, 3)
    assert error.value.status_code == 422
    assert error.value.detail == "Для подразделения «Физфак» не задан подписант графика"
