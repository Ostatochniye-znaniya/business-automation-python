import re
from functools import lru_cache
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.config import get_settings
from app.core.exceptions import NotFoundError, ValidationError


def validate_key(key: str) -> None:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*(?:\.[a-zA-Z0-9]+)?", key):
        raise ValidationError("Недопустимый ключ документа")


def local_path(key: str) -> Path:
    root = Path(get_settings().REPORT_STORAGE_DIR).resolve()
    path = (root / key).resolve()
    if not path.is_relative_to(root):
        raise ValidationError("Недопустимый ключ документа")
    return path


@lru_cache
def object_storage():
    settings = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=settings.S3_ENDPOINT,
        region_name=settings.S3_REGION,
        aws_access_key_id=settings.S3_ACCESS_KEY,
        aws_secret_access_key=settings.S3_SECRET_KEY.get_secret_value()
        if settings.S3_SECRET_KEY
        else None,
        config=Config(s3={"addressing_style": "path"}, connect_timeout=5, read_timeout=30),
    )


def write_document(key: str, content: bytes, content_type: str) -> None:
    validate_key(key)
    settings = get_settings()
    if settings.S3_ENDPOINT:
        object_storage().put_object(
            Bucket=settings.S3_BUCKET,
            Key=key,
            Body=content,
            ContentType=content_type,
        )
    else:
        path = local_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as file:
            file.write(content)


def read_document(key: str) -> bytes:
    validate_key(key)
    settings = get_settings()
    limit = (
        max(settings.MAX_REPORT_BYTES, 25 * 1024**2)
        if key.startswith(("analytics/", "analytical-reports/"))
        else settings.MAX_REPORT_BYTES
    )
    try:
        if settings.S3_ENDPOINT:
            response = object_storage().get_object(Bucket=settings.S3_BUCKET, Key=key)
            with response["Body"] as body:
                content = body.read(limit + 1)
        else:
            with local_path(key).open("rb") as file:
                content = file.read(limit + 1)
    except FileNotFoundError as exc:
        raise NotFoundError("Файл не найден в хранилище") from exc
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"NoSuchKey", "NotFound", "404"}:
            raise NotFoundError("Файл не найден в хранилище") from exc
        raise
    if len(content) > limit:
        raise ValidationError("Файл превышает допустимый размер")
    return content


def delete_document(key: str) -> None:
    validate_key(key)
    settings = get_settings()
    if settings.S3_ENDPOINT:
        object_storage().delete_object(Bucket=settings.S3_BUCKET, Key=key)
    else:
        local_path(key).unlink(missing_ok=True)
