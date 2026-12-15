from app.db.base import Base


class User(Base):
    __table__ = Base.metadata.tables["users"]


class Role(Base):
    __table__ = Base.metadata.tables["roles"]


class UserRole(Base):
    __table__ = Base.metadata.tables["user_role"]


class Status(Base):
    __table__ = Base.metadata.tables["statuses"]


class UserRoleChange(Base):
    __table__ = Base.metadata.tables["user_role_changes"]


class EmployeeRightsRequest(Base):
    __table__ = Base.metadata.tables["employee_rigths_requests"]
