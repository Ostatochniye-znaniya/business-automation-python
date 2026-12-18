import io

import pytest
from openpyxl import Workbook


def employee_file(*employees):
    workbook = Workbook()
    workbook.active.append(("external_id", "full_name"))
    for employee in employees:
        workbook.active.append(employee)
    content = io.BytesIO()
    workbook.save(content)
    workbook.close()
    return {
        "file": (
            "employees.xlsx",
            content.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    }


async def employee_directory(client):
    response = await client.get("/api/administration/users")
    assert response.status_code == 200, response.text
    return {user["external_id"]: user for user in response.json()["items"]}


@pytest.mark.parametrize("deactivate_missing", [False, True], ids=["regular", "full"])
async def test_xlsx_employee_sync(client, workflow, deactivate_missing):
    admin = workflow["admin"]
    teacher = workflow["teacher"]
    guest = workflow["guest"]
    before = await employee_directory(client)
    assert before[guest.external_id]["is_active"] is True

    response = await client.post(
        "/api/administration/imports/employees",
        params={"deactivate_missing": deactivate_missing},
        files=employee_file(
            (admin.external_id, admin.full_name),
            (teacher.external_id, "Обновлённый преподаватель"),
            ("xlsx-new-employee", "Новый сотрудник"),
        ),
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"status": "SUCCESS", "records_processed": 3}

    after = await employee_directory(client)
    assert after[admin.external_id] == before[admin.external_id]
    assert after[teacher.external_id] == {
        **before[teacher.external_id],
        "full_name": "Обновлённый преподаватель",
    }
    assert after[guest.external_id] == {
        **before[guest.external_id],
        "is_active": not deactivate_missing,
    }
    assert after["xlsx-new-employee"]["full_name"] == "Новый сотрудник"
    assert after["xlsx-new-employee"]["is_active"] is True


async def test_full_xlsx_sync_requires_current_admin(client, workflow):
    teacher = workflow["teacher"]
    before = await employee_directory(client)

    response = await client.post(
        "/api/administration/imports/employees",
        params={"deactivate_missing": True},
        files=employee_file(
            (teacher.external_id, "Изменённый преподаватель"),
            ("xlsx-new-employee", "Новый сотрудник"),
        ),
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "Полный импорт должен содержать текущего администратора"
    assert await employee_directory(client) == before
