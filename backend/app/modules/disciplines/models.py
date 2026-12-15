from app.db.base import Base


class Discipline(Base):
    __table__ = Base.metadata.tables["disciplines"]


class DisciplineTeacher(Base):
    __table__ = Base.metadata.tables["discipline_teacher"]
