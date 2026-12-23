"""Mock authentication profiles and request resolution matching KnowledgeApp (C#)."""

from dataclasses import dataclass

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.queries import execute, rows


@dataclass(frozen=True)
class MockProfile:
    template_id: int
    external_id: str
    system_role_name: str
    role: str
    role_slug: str
    full_name: str
    email: str
    description: str


MOCK_PROFILES: tuple[MockProfile, ...] = (
    MockProfile(
        template_id=1,
        external_id="mock-admin-001",
        system_role_name="Admin",
        role="Администратор",
        role_slug="admin",
        full_name="Смирнов Алексей Владимирович",
        email="admin.mock@mospolytech.ru",
        description="Полный доступ ко всем модулям, администрированию пользователей и отчетам",
    ),
    MockProfile(
        template_id=2,
        external_id="mock-lpr-002",
        system_role_name="LPR",
        role="Лицо, принимающее решения (ЛПР)",
        role_slug="lpr",
        full_name="Кузнецова Елена Николаевна",
        email="lpr.mock@mospolytech.ru",
        description=(
            "Утверждение результатов, просмотр сводных отчетов и ключевых показателей (ЛПР)"
        ),
    ),
    MockProfile(
        template_id=3,
        external_id="mock-hod-003",
        system_role_name="HOD",
        role="Заведующий кафедрой",
        role_slug="hod",
        full_name="Васильев Дмитрий Сергеевич",
        email="hod.mock@mospolytech.ru",
        description=(
            "Управление кафедрой, распределение нагрузки преподавателей, согласование графиков"
        ),
    ),
    MockProfile(
        template_id=4,
        external_id="mock-teacher-004",
        system_role_name="Teacher",
        role="Преподаватель",
        role_slug="teacher",
        full_name="Петров Михаил Александрович",
        email="teacher.mock@mospolytech.ru",
        description="Проведение тестирования, выставление баллов, просмотр своих дисциплин и групп",
    ),
    MockProfile(
        template_id=5,
        external_id="mock-rod-005",
        system_role_name="ROD",
        role="Руководитель факультета / института",
        role_slug="rod",
        full_name="Морозова Ольга Игоревна",
        email="rod.mock@mospolytech.ru",
        description="Контроль успеваемости на уровне факультета/института, сводная статистика",
    ),
    MockProfile(
        template_id=6,
        external_id="mock-resp-006",
        system_role_name="DepartmentResponsible",
        role="Ответственный за подразделение",
        role_slug="department_responsible",
        full_name="Воронов Сергей Павлович",
        email="resp.mock@mospolytech.ru",
        description="Координация расписания и тестирования в подразделении",
    ),
    MockProfile(
        template_id=7,
        external_id="mock-student-007",
        system_role_name="Student",
        role="Студент",
        role_slug="student",
        full_name="Федоров Иван Сергеевич",
        email="student.mock@mospolytech.ru",
        description="Прохождение тестирования, просмотр личных результатов и расписания",
    ),
    MockProfile(
        template_id=8,
        external_id="mock-guest-008",
        system_role_name="Guest",
        role="Гость",
        role_slug="guest",
        full_name="Гостевой Пользователь",
        email="guest.mock@mospolytech.ru",
        description="Базовый доступ гостя: подача заявки на получение роли сотрудника",
    ),
)

MOCK_PROFILES_BY_SLUG = {p.role_slug: p for p in MOCK_PROFILES}
MOCK_PROFILES_BY_EXTERNAL_ID = {p.external_id: p for p in MOCK_PROFILES}
MOCK_EXTERNAL_IDS = frozenset(MOCK_PROFILES_BY_EXTERNAL_ID)

_ROLE_ALIASES: dict[str, str] = {
    "admin": "admin",
    "administrator": "admin",
    "админ": "admin",
    "администратор": "admin",
    "lpr": "lpr",
    "лпр": "lpr",
    "лицо, принимающее решения": "lpr",
    "лицо, принимающее решения (лпр)": "lpr",
    "hod": "hod",
    "chair_head": "hod",
    "зав": "hod",
    "заведующий": "hod",
    "заведующий кафедрой": "hod",
    "руководитель подразделения": "hod",
    "руководитель подразделения (заведующий кафедрой)": "hod",
    "teacher": "teacher",
    "преподаватель": "teacher",
    "препод": "teacher",
    "учитель": "teacher",
    "rod": "rod",
    "department_head": "rod",
    "декан": "rod",
    "руководитель факультета": "rod",
    "руководитель института": "rod",
    "руководитель факультета / института": "rod",
    "departmentresponsible": "department_responsible",
    "department_responsible": "department_responsible",
    "ответственный за подразделение": "department_responsible",
    "ответственный": "department_responsible",
    "resp": "department_responsible",
    "student": "student",
    "студент": "student",
    "guest": "guest",
    "гость": "guest",
}


def mock_auth_enabled() -> bool:
    return get_settings().MOCK_AUTH_ENABLED


def _normalize_identifier(value: str) -> str:
    clean = value.strip().casefold().replace("ё", "е")
    if clean.startswith("mock-"):
        clean = clean[5:]
    elif clean.startswith("mock_"):
        clean = clean[5:]
    return clean.strip()


def resolve_mock_profile(role_identifier: str | None) -> MockProfile | None:
    if not role_identifier or not role_identifier.strip():
        role_identifier = get_settings().MOCK_AUTH_DEFAULT_ROLE

    raw = role_identifier.strip()
    normalized = _normalize_identifier(raw)

    for profile in MOCK_PROFILES:
        if profile.role_slug.casefold() == normalized:
            return profile
    for profile in MOCK_PROFILES:
        if profile.system_role_name.casefold() == normalized:
            return profile
    for profile in MOCK_PROFILES:
        if profile.role.casefold().replace("ё", "е") == raw.casefold().replace("ё", "е"):
            return profile
    if raw.isascii() and raw.isdecimal():
        parsed = int(raw)
        for profile in MOCK_PROFILES:
            if profile.template_id == parsed:
                return profile
    slug = _ROLE_ALIASES.get(normalized)
    if slug is not None:
        return MOCK_PROFILES_BY_SLUG[slug]
    return None


def default_mock_profile() -> MockProfile:
    return resolve_mock_profile(get_settings().MOCK_AUTH_DEFAULT_ROLE) or MOCK_PROFILES[0]


def extract_mock_role_candidate(request: Request) -> str | None:
    header_name = get_settings().MOCK_AUTH_HEADER_NAME
    if header_name:
        custom = request.headers.get(header_name, "").strip()
        if custom:
            return custom

    x_role = request.headers.get("x-role", "").strip()
    if x_role:
        return x_role

    authorization = request.headers.get("authorization", "").strip()
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.casefold() == "bearer" and token.strip():
            return token.strip()

    for param in ("mock_role", "role"):
        value = request.query_params.get(param, "").strip()
        if value:
            return value

    for cookie_name in ("mock_role", "user_role"):
        value = request.cookies.get(cookie_name, "").strip()
        if value:
            return value

    return None


def resolve_request_mock_profile(request: Request) -> MockProfile:
    candidate = extract_mock_role_candidate(request)
    if candidate:
        return resolve_mock_profile(candidate) or default_mock_profile()
    return default_mock_profile()


async def _ensure_active_status_id(db: AsyncSession) -> int:
    existing = await rows(
        db, "SELECT id FROM statuses WHERE status_name=:name LIMIT 1", name="Активен"
    )
    if existing:
        return existing[0]["id"]
    created = await execute(db, "INSERT INTO statuses (status_name) VALUES (:name)", name="Активен")
    return created.lastrowid


async def _ensure_role_id(db: AsyncSession, role_name: str) -> int:
    existing = await rows(db, "SELECT id FROM roles WHERE role_name=:name LIMIT 1", name=role_name)
    if existing:
        return existing[0]["id"]
    created = await execute(db, "INSERT INTO roles (role_name) VALUES (:name)", name=role_name)
    return created.lastrowid


async def ensure_mock_profile(db: AsyncSession, profile: MockProfile) -> int:
    status_id = await _ensure_active_status_id(db)
    role_id = await _ensure_role_id(db, profile.role)
    existing = await rows(
        db,
        """SELECT id, external_id FROM users
        WHERE CAST(external_id AS BINARY)=CAST(:ext AS BINARY) OR email=:email
        ORDER BY id LIMIT 1""",
        ext=profile.external_id,
        email=profile.email,
    )
    if existing:
        uid = existing[0]["id"]
        if not existing[0]["external_id"]:
            await execute(
                db,
                "UPDATE users SET external_id=:ext WHERE id=:uid",
                ext=profile.external_id,
                uid=uid,
            )
    else:
        created = await execute(
            db,
            """INSERT INTO users (external_id, name, email, status_id)
            VALUES (:ext, :name, :email, :status_id)""",
            ext=profile.external_id,
            name=profile.full_name,
            email=profile.email,
            status_id=status_id,
        )
        uid = created.lastrowid

    assigned = await rows(db, "SELECT id FROM user_role WHERE user_id=:uid LIMIT 1", uid=uid)
    if not assigned:
        await execute(
            db, "INSERT INTO user_role (user_id, role_id) VALUES (:uid, :rid)", uid=uid, rid=role_id
        )
    return uid


async def ensure_mock_users(db: AsyncSession) -> dict[str, int]:
    ids: dict[str, int] = {}
    for profile in MOCK_PROFILES:
        ids[profile.role_slug] = await ensure_mock_profile(db, profile)
    return ids


def serialize_mock_profile(profile: MockProfile, db_id: int | None = None) -> dict:
    return {
        "id": db_id if db_id is not None else profile.template_id,
        "role": profile.role,
        "role_slug": profile.role_slug,
        "system_role_name": profile.system_role_name,
        "name": profile.full_name,
        "email": profile.email,
        "description": profile.description,
    }
