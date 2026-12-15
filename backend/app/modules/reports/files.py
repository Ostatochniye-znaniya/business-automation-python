import logging
import re
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import HTTPException, Response
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.modules.reports.storage import delete_document, read_document, write_document

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def download(content, name, mime=PDF):
    return Response(
        content,
        media_type=mime,
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


async def stored(key, name):
    if not key:
        raise HTTPException(404, "Документ не загружен")
    return download(
        await run_in_threadpool(read_document, key),
        name or key.split("/")[-1],
        DOCX if key.lower().endswith(".docx") else PDF,
    )


@asynccontextmanager
async def upload_transaction(db):
    """Remove uncommitted objects on write failure, old objects only after commit."""
    created = []
    replaced = []

    async def put(key, content, mime, old=None):
        await run_in_threadpool(write_document, key, content, mime)
        created.append(key)
        if old:
            replaced.append(old)

    cleanup = created
    try:
        async with db.begin():
            yield put
        cleanup = replaced
    finally:
        for key in cleanup:
            try:
                await run_in_threadpool(delete_document, key)
            except Exception:
                logging.getLogger(__name__).exception("Could not remove unused document")


async def upload(file, ext):
    name = (file.filename or "").replace("\\", "/").split("/")[-1]
    expected = DOCX if ext == ".docx" else PDF
    if file.content_type and file.content_type.split(";")[0] not in {
        expected,
        "application/octet-stream",
    }:
        raise HTTPException(415, "Тип файла не соответствует расширению")
    if not name.lower().endswith(ext) or len(name) > 255:
        raise HTTPException(422, f"Ожидается файл {ext}")
    name = (re.sub(r"[^\w -]", "", name[: -len(ext)]).strip(" -_") or "document") + ext
    limit = get_settings().MAX_REPORT_BYTES
    blob = await file.read(limit + 1)
    if not blob or len(blob) > limit:
        raise HTTPException(413, "Пустой или слишком большой файл")
    if ext == ".pdf" and (not blob.startswith(b"%PDF-") or b"%%EOF" not in blob[-1024:]):
        raise HTTPException(422, "Некорректный PDF")
    return name, blob
