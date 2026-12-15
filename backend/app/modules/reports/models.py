from app.db.base import Base


class Report(Base):
    __table__ = Base.metadata.tables["reports"]


class ReportAssessmentResult(Base):
    __table__ = Base.metadata.tables["report_assessment_results"]


class ScheduleDocument(Base):
    __table__ = Base.metadata.tables["schedule_documents"]


class AnalyticalReportDocument(Base):
    __table__ = Base.metadata.tables["analytical_report_documents"]
