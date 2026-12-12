"""Optional access to the university's authenticated student directory."""

import base64
import hashlib
import json
from urllib.parse import urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request, Response

from app.core.config import get_settings

COOKIE = "py_directory"
MAX_RESPONSE = 2 * 1024 * 1024
TOKEN_TTL = 60 * 60


def directory_cipher():
    secret = get_settings().SHARED_SESSION_SECRET
    if not secret or len(secret.get_secret_value()) < 32:
        raise HTTPException(503, "Для университетского справочника нужен ключ сессии")
    digest = hashlib.sha256(("student-directory:" + secret.get_secret_value()).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def bind_directory_token(response: Response, user_id: int, token: str):
    if not get_settings().SHARED_STUDENT_DIRECTORY_URL:
        return
    if len(token.encode()) > 2600:
        response.delete_cookie(COOKIE, path="/py")
        return
    encrypted = directory_cipher().encrypt(json.dumps([user_id, token]).encode()).decode()
    response.set_cookie(
        COOKIE,
        encrypted,
        max_age=TOKEN_TTL,
        path="/py",
        httponly=True,
        samesite="lax",
        secure=get_settings().APP_ENV == "production",
    )


def directory_token(request: Request, user_id: int):
    authorization = request.headers.get("authorization", "")
    scheme, _, value = authorization.partition(" ")
    if scheme.casefold() == "bearer" and value:
        return value
    cookie = request.cookies.get(COOKIE)
    if cookie:
        try:
            owner, token = json.loads(directory_cipher().decrypt(cookie.encode(), ttl=TOKEN_TTL))
            if owner == user_id:
                return token
        except (InvalidToken, ValueError):
            pass
    raise HTTPException(401, "Войдите заново для доступа к университетскому списку студентов")


def parse_roster(value):
    for _ in range(5):
        if not isinstance(value, dict):
            break
        fields = {k.casefold(): v for k, v in value.items()}
        value = next(
            (fields[k] for k in ("students", "data", "result", "items") if k in fields), None
        )
    if not isinstance(value, list) or len(value) > 1000:
        raise ValueError("Invalid student list")
    names = []
    for item in value:
        if isinstance(item, str):
            name = item
        elif isinstance(item, dict):
            data = {k.casefold(): v.strip() for k, v in item.items() if isinstance(v, str)}

            def field(*keys):
                return next((data[k] for k in keys if data.get(k)), "")

            name = field("fio", "fullname", "full_name", "studentname", "student_name", "фио")
            if not name:
                surname = field("surname", "lastname", "last_name")
                given_name = field("firstname", "first_name", "name")
                patronymic = field("patronymic", "middlename", "middle_name")
                name = " ".join(part for part in (surname, given_name, patronymic) if part)
        else:
            raise ValueError("Invalid student record")
        name = " ".join(name.split())
        if not name or len(name) > 255:
            raise ValueError("Invalid student name")
        names.append(name)
    return dict(enumerate(names, 1))


async def fetch_roster(request: Request, user_id: int, group: str):
    endpoint = get_settings().SHARED_STUDENT_DIRECTORY_URL
    if not endpoint:
        raise HTTPException(409, "Заполните состав группы в разделе «Учебные связи»")
    url = urlsplit(endpoint)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.fragment:
        raise HTTPException(503, "Некорректный адрес университетского справочника")
    token = directory_token(request, user_id)
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            async with client.stream(
                "GET",
                endpoint,
                params={"group": group},
                headers={"Authorization": f"Bearer {token}"},
            ) as response:
                if response.status_code in {401, 403}:
                    raise HTTPException(401, "Университетский справочник отклонил сессию")
                response.raise_for_status()
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE:
                        raise ValueError("Student list too large")
        roster = parse_roster(json.loads(body))
    except (ValueError, httpx.HTTPError) as error:
        raise HTTPException(502, "Не удалось получить список студентов из университета") from error
    if not roster:
        raise HTTPException(409, "Университетский справочник вернул пустой список группы")
    return roster
