from app.ef import workflow


class FakeActor:
    def __init__(self, roles):
        self.roles = roles

    def has_role(self, allowed):
        return bool(set(self.roles) & set(allowed))


def row(faculty_id, faculty_name, chair, department_name, group_id):
    return {
        "faculty_id": faculty_id,
        "faculty_name": faculty_name,
        "chair": chair,
        "department_name": department_name,
        "group_id": group_id,
        "status": "COMPLETED",
        "discipline_id": group_id,
        "electronic_status": "APPROVED",
        "paper_status": "APPROVED",
        "final_status": "COMPLETE",
    }


async def test_dashboard_groups_by_faculty_for_admin(monkeypatch):
    calls = []

    async def fake_checks(db, actor, period, **kwargs):
        calls.append(kwargs)
        return [
            row(1, "ФИТ", 11, "Кафедра ИТ", 1),
            row(1, "ФИТ", 11, "Кафедра ИТ", 2),
            row(2, "ФЭУ", 21, "Кафедра экономики", 3),
        ]

    monkeypatch.setattr(workflow, "checks", fake_checks)

    result = await workflow.dashboard(1, None, FakeActor({"admin"}))

    assert calls == [{"dashboard": True}]
    assert {item["name"] for item in result["departments"]} == {"ФИТ", "ФЭУ"}
    assert {item["id"] for item in result["departments"]} == {1, 2}


async def test_dashboard_groups_by_department_for_hod(monkeypatch):
    async def fake_checks(db, actor, period, **kwargs):
        return [
            row(1, "ФИТ", 11, "Кафедра ИТ", 1),
            row(1, "ФИТ", 12, "Кафедра ИВТ", 2),
        ]

    monkeypatch.setattr(workflow, "checks", fake_checks)

    result = await workflow.dashboard(1, None, FakeActor({"hod"}))

    assert {item["name"] for item in result["departments"]} == {
        "Кафедра ИТ",
        "Кафедра ИВТ",
    }
    assert {item["id"] for item in result["departments"]} == {11, 12}


async def test_dashboard_groups_by_faculty_for_rod(monkeypatch):
    async def fake_checks(db, actor, period, **kwargs):
        return [
            row(1, "ФИТ", 11, "Кафедра ИТ", 1),
            row(1, "ФИТ", 12, "Кафедра ИВТ", 2),
        ]

    monkeypatch.setattr(workflow, "checks", fake_checks)

    result = await workflow.dashboard(1, None, FakeActor({"rod"}))

    assert [item["name"] for item in result["departments"]] == ["ФИТ"]
    assert [item["id"] for item in result["departments"]] == [1]
