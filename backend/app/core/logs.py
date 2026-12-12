"""Record server errors in the technical log used by the shared admin panel."""

import asyncio
import logging
from uuid import uuid4

from fastapi import Request

from app.db.queries import execute
from app.db.session import session_factory

logger = logging.getLogger(__name__)


async def record_failure(request: Request, *, status_code: int, exception_type: str | None = None):
    trace_id = uuid4().hex
    route = request.scope.get("route")
    # Keep route templates and exception class names. Bodies, cookies, query strings
    # and exception messages can contain SSO tokens, connection strings or student data.
    route_path = getattr(route, "path", None)
    try:
        async with asyncio.timeout(1), session_factory.begin() as db:
            await execute(
                db,
                """INSERT INTO system_logs(created_at,level,service,category,message,trace_id,
                       details,request_method,request_path)
                   VALUES(UTC_TIMESTAMP(6),'Error','python','HTTP',:message,:trace,
                          :details,:method,:path)""",
                message=f"HTTP {status_code}",
                trace=trace_id,
                details=exception_type,
                method=request.method[:16],
                path=route_path,
            )
    except Exception:
        logger.warning("Could not save technical log for trace %s", trace_id)
    return trace_id
