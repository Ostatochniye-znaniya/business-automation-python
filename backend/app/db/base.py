"""All ORM mappings use the same metadata as the local KnowledgeApp bootstrap."""

from sqlalchemy.orm import DeclarativeBase

from app.db.tables import metadata as shared_metadata


class Base(DeclarativeBase):
    metadata = shared_metadata
