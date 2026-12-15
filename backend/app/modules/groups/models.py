from app.db.base import Base


class StudyGroup(Base):
    __table__ = Base.metadata.tables["study_groups"]


class StudyProgram(Base):
    __table__ = Base.metadata.tables["study_programs"]


class StudyProgramDiscipline(Base):
    __table__ = Base.metadata.tables["study_program_disciplines"]


class RecommendationHistory(Base):
    __table__ = Base.metadata.tables["recommendation_history"]


class GroupParticipationDecision(Base):
    __table__ = Base.metadata.tables["group_participation_decisions"]
