from app.db.base import Base


class Semester(Base):
    __table__ = Base.metadata.tables["semesters"]


class TestingPlanningState(Base):
    __table__ = Base.metadata.tables["testing_planning_state"]
