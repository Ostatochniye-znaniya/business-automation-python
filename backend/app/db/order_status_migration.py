"""Extend the existing MySQL order status constraint. Run before deploying the API."""

import asyncio

from sqlalchemy import text


async def upgrade_order_status(connection):
    rows = (await connection.execute(text("""
        SELECT CHECK_CLAUSE FROM information_schema.CHECK_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE() AND CONSTRAINT_NAME = 'CK_orders_status'
    """))).scalars().all()
    if rows and "'project'" in rows[0]:
        return
    clauses = []
    if rows:
        clauses.append("DROP CHECK CK_orders_status")
    clauses.append("ADD CONSTRAINT CK_orders_status CHECK (status IN ('draft','project','issued'))")
    await connection.execute(text("ALTER TABLE orders " + ", ".join(clauses)))


async def main():
    from app.db.session import engine

    try:
        async with engine.begin() as connection:
            await upgrade_order_status(connection)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
