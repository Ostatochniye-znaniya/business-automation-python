from app.db.base import Base


class Department(Base):
    __table__ = Base.metadata.tables["departments"]


class Faculty(Base):
    __table__ = Base.metadata.tables["faculties"]
