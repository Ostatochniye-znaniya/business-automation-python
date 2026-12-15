from app.db.base import Base


class Student(Base):
    __table__ = Base.metadata.tables["students"]
