from app.db.base import Base


class Testing(Base):
    __table__ = Base.metadata.tables["testing"]


class TestingChange(Base):
    __table__ = Base.metadata.tables["testing_changes"]


class TestingTeacherApproval(Base):
    __table__ = Base.metadata.tables["testing_teacher_approval"]


class WorkflowNotification(Base):
    __table__ = Base.metadata.tables["workflow_notifications"]
