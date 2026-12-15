from app.db.base import Base


class TestingStudentResult(Base):
    __table__ = Base.metadata.tables["testing_student_results"]
