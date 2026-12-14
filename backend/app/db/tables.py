"""MySQL schema for local development and tests, from the EF Core migrations.

The application never applies these definitions to an existing university database.
"""

from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, MetaData, Table, text
from sqlalchemy.dialects import mysql

metadata = MetaData()

Table(
    "__EFMigrationsHistory",
    metadata,
    Column("MigrationId", mysql.VARCHAR(150), primary_key=True),
    Column("ProductVersion", mysql.VARCHAR(32), nullable=False),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "audit_logs",
    metadata,
    Column("id", mysql.BIGINT(), primary_key=True),
    Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
    Column("actor_user_id", mysql.INTEGER()),
    Column("actor_name", mysql.VARCHAR(255), nullable=False),
    Column("actor_role", mysql.VARCHAR(255)),
    Column("action", mysql.VARCHAR(64), nullable=False),
    Column("entity_type", mysql.VARCHAR(64), nullable=False),
    Column("entity_id", mysql.VARCHAR(64)),
    Column("entity_label", mysql.VARCHAR(255)),
    Column("previous_state", mysql.VARCHAR(2000)),
    Column("new_state", mysql.VARCHAR(2000)),
    Column("reason", mysql.VARCHAR(1000)),
    Column("ip_address", mysql.VARCHAR(64)),
    Index("ix_audit_logs_actor_created", "actor_user_id", "created_at"),
    Index("ix_audit_logs_created", "created_at"),
    Index("ix_audit_logs_entity", "entity_type", "entity_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "faculties",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column("faculty_name", mysql.VARCHAR(255), nullable=False),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "order_number_sequence",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True, autoincrement=False),
    Column("last_number", mysql.BIGINT(), nullable=False),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "roles",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column("role_name", mysql.VARCHAR(255), nullable=False),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "semesters",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column("semester_year", mysql.INTEGER(), nullable=False),
    Column("semester_part", mysql.INTEGER(), nullable=False),
    Column("year_part", mysql.INTEGER(), nullable=False, server_default=text("'0'")),
    Column("student_list_formation_end_date", mysql.DATE()),
    Column("student_list_formation_start_date", mysql.DATE()),
    CheckConstraint(
        "(((`student_list_formation_start_date` is null) and (`student_list_formation_end_date` is null)) or ((`student_list_formation_start_date` is not null) and (`student_list_formation_end_date` is not null) and (`student_list_formation_end_date` >= `student_list_formation_start_date`)))",
        name="CK_semesters_student_list_period",
    ),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "statuses",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column("status_name", mysql.VARCHAR(255), nullable=False),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "system_logs",
    metadata,
    Column("id", mysql.BIGINT(), primary_key=True),
    Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
    Column("level", mysql.VARCHAR(16), nullable=False),
    Column("service", mysql.VARCHAR(128), nullable=False),
    Column("category", mysql.VARCHAR(255), nullable=False),
    Column("message", mysql.VARCHAR(2000), nullable=False),
    Column("trace_id", mysql.VARCHAR(64)),
    Column("details", mysql.TEXT()),
    Column("request_method", mysql.VARCHAR(16)),
    Column("request_path", mysql.VARCHAR(512)),
    Index("ix_system_logs_created", "created_at"),
    Index("ix_system_logs_level_created", "level", "created_at"),
    Index("ix_system_logs_trace", "trace_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "system_settings",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True, autoincrement=False),
    Column("support_email", mysql.VARCHAR(255)),
    Column("support_phone", mysql.VARCHAR(32)),
    Column("welcome_text", mysql.TEXT()),
    Column("access_request_instructions", mysql.TEXT()),
    Column("notification_template", mysql.TEXT()),
    Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
    Column("updated_by_user_id", mysql.INTEGER()),
    Column("updated_by_name", mysql.VARCHAR(255)),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "analytical_report_documents",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column(
        "semester_id",
        mysql.INTEGER(),
        ForeignKey(
            "semesters.id", name="analytical_report_documents_semester_fk", ondelete="RESTRICT"
        ),
        nullable=False,
    ),
    Column(
        "faculty_id",
        mysql.INTEGER(),
        ForeignKey(
            "faculties.id", name="analytical_report_documents_faculty_fk", ondelete="RESTRICT"
        ),
    ),
    Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
    Column("file_key", mysql.VARCHAR(1024), nullable=False),
    Column("file_name", mysql.VARCHAR(255), nullable=False),
    Column("group_count", mysql.INTEGER(), nullable=False),
    Column("student_count", mysql.INTEGER(), nullable=False),
    Column("aggregate_data_json", mysql.LONGTEXT()),
    Index("IX_analytical_report_documents_semester_id", "semester_id"),
    Index(
        "ix_analytical_report_documents_scope_created", "faculty_id", "semester_id", "created_at"
    ),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "departments",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column("name", mysql.VARCHAR(255), nullable=False),
    Column(
        "faculty_id",
        mysql.INTEGER(),
        ForeignKey("faculties.id", name="departments_ibfk_1", ondelete="CASCADE"),
    ),
    Index("faculty_id", "faculty_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "testing_planning_state",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True, autoincrement=False),
    Column(
        "current_semester_id",
        mysql.INTEGER(),
        ForeignKey(
            "semesters.id",
            name="FK_testing_planning_state_semesters_current_semester_id",
            ondelete="RESTRICT",
        ),
    ),
    Column("initialized_at", mysql.DATETIME(fsp=6)),
    Column("version", mysql.BIGINT(), nullable=False),
    Index("IX_testing_planning_state_current_semester_id", "current_semester_id"),
    CheckConstraint("(`id` = 1)", name="CK_testing_planning_state_singleton"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "disciplines",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column("name", mysql.VARCHAR(255), nullable=False),
    Column(
        "department_id",
        mysql.INTEGER(),
        ForeignKey("departments.id", name="disciplines_ibfk_1", ondelete="CASCADE"),
    ),
    Index("department_id", "department_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "study_programs",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column("name", mysql.VARCHAR(255), nullable=False),
    Column(
        "department_id",
        mysql.INTEGER(),
        ForeignKey("departments.id", name="study_programs_ibfk_1", ondelete="CASCADE"),
    ),
    Column("cypher_of_the_direction", mysql.VARCHAR(255)),
    Index("department_id1", "department_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "users",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column("name", mysql.VARCHAR(255)),
    Column("email", mysql.VARCHAR(255)),
    Column("password", mysql.VARCHAR(255)),
    Column("status_id", mysql.INTEGER(), ForeignKey("statuses.id", name="users_ibfk_1")),
    Column("faculty_id", mysql.INTEGER(), ForeignKey("faculties.id", name="users_ibfk_2")),
    Column("external_id", mysql.VARCHAR(255)),
    Column(
        "department_id",
        mysql.INTEGER(),
        ForeignKey("departments.id", name="users_department_fk", ondelete="SET NULL"),
    ),
    Column("last_login_at", mysql.DATETIME(fsp=6)),
    Index("email", "email", unique=True),
    Index("faculty_id1", "faculty_id"),
    Index("status_id", "status_id"),
    Index("users_department_id", "department_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "discipline_teacher",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column(
        "discipline_id",
        mysql.INTEGER(),
        ForeignKey("disciplines.id", name="discipline_teacher_ibfk_1", ondelete="CASCADE"),
    ),
    Column(
        "responsible_teacher_id",
        mysql.INTEGER(),
        ForeignKey("users.id", name="discipline_teacher_ibfk_2", ondelete="CASCADE"),
    ),
    Index("discipline_id", "discipline_id"),
    Index("responsible_teacher_id", "responsible_teacher_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "employee_rigths_requests",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column("full_name", mysql.VARCHAR(255)),
    Column("structural_division", mysql.VARCHAR(255)),
    Column("job_name", mysql.VARCHAR(255)),
    Column("job_start", mysql.DATE(), nullable=False),
    Column("job_end", mysql.DATE()),
    Column("is_active", mysql.TINYINT(display_width=1), nullable=False),
    Column("category_name", mysql.VARCHAR(255)),
    Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
    Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
    Column(
        "user_id",
        mysql.INTEGER(),
        ForeignKey(
            "users.id", name="FK_employee_rigths_requests_users_user_id", ondelete="CASCADE"
        ),
        nullable=False,
    ),
    Index("IX_employee_rigths_requests_user_id", "user_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "reports",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column(
        "discipline_id",
        mysql.INTEGER(),
        ForeignKey("disciplines.id", name="reports_ibfk_1", ondelete="CASCADE"),
    ),
    Column(
        "teacher_id",
        mysql.INTEGER(),
        ForeignKey("users.id", name="reports_ibfk_2", ondelete="CASCADE"),
    ),
    Column("file_path", mysql.VARCHAR(255)),
    Column("is_correct", mysql.TINYINT(display_width=1)),
    Column("result_of_attestation", mysql.TEXT()),
    Column("done_in_paper_form", mysql.TINYINT(display_width=1)),
    Column("done_in_electronic_form", mysql.TINYINT(display_width=1)),
    Column("all_done", mysql.TINYINT(display_width=1)),
    Column("file_name", mysql.VARCHAR(255)),
    Column("review_comment", mysql.VARCHAR(1000)),
    Column("reviewed_at", mysql.DATETIME(fsp=6)),
    Column(
        "reviewed_by_user_id",
        mysql.INTEGER(),
        ForeignKey("users.id", name="reports_reviewed_by_fk", ondelete="SET NULL"),
    ),
    Column("status", mysql.VARCHAR(20)),
    Column("uploaded_at", mysql.DATETIME(fsp=6)),
    Column("assessment_type", mysql.VARCHAR(20)),
    Index("IX_reports_reviewed_by_user_id", "reviewed_by_user_id"),
    Index("discipline_id1", "discipline_id"),
    Index("reports_status", "status"),
    Index("teacher_id", "teacher_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "schedule_documents",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column(
        "faculty_id",
        mysql.INTEGER(),
        ForeignKey("faculties.id", name="schedule_documents_faculty_fk", ondelete="CASCADE"),
        nullable=False,
    ),
    Column(
        "semester_id",
        mysql.INTEGER(),
        ForeignKey("semesters.id", name="schedule_documents_semester_fk", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("file_key", mysql.VARCHAR(255), nullable=False),
    Column("file_name", mysql.VARCHAR(255), nullable=False),
    Column("file_size", mysql.BIGINT(), nullable=False),
    Column("uploaded_at", mysql.DATETIME(fsp=6), nullable=False),
    Column(
        "uploaded_by_user_id",
        mysql.INTEGER(),
        ForeignKey("users.id", name="schedule_documents_uploaded_by_fk", ondelete="SET NULL"),
    ),
    Column("status", mysql.VARCHAR(20), nullable=False),
    Column("review_comment", mysql.VARCHAR(1000)),
    Column("reviewed_at", mysql.DATETIME(fsp=6)),
    Column(
        "reviewed_by_user_id",
        mysql.INTEGER(),
        ForeignKey("users.id", name="schedule_documents_reviewed_by_fk", ondelete="SET NULL"),
    ),
    Index("IX_schedule_documents_reviewed_by_user_id", "reviewed_by_user_id"),
    Index("IX_schedule_documents_semester_id", "semester_id"),
    Index("IX_schedule_documents_uploaded_by_user_id", "uploaded_by_user_id"),
    Index("schedule_documents_faculty_semester", "faculty_id", "semester_id", unique=True),
    Index("schedule_documents_status", "status"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "study_groups",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column("group_number", mysql.VARCHAR(50), nullable=False),
    Column(
        "study_program_id",
        mysql.INTEGER(),
        ForeignKey("study_programs.id", name="study_groups_ibfk_1", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("is_active", mysql.TINYINT(display_width=1), nullable=False, server_default=text("'1'")),
    Column("education_level", mysql.VARCHAR(16)),
    Index("study_program_id", "study_program_id"),
    CheckConstraint(
        "(`education_level` in ('bachelor','specialist','master'))",
        name="CK_study_groups_education_level",
    ),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "study_program_disciplines",
    metadata,
    Column(
        "study_program_id",
        mysql.INTEGER(),
        ForeignKey(
            "study_programs.id",
            name="FK_study_program_disciplines_study_programs_study_program_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
        autoincrement=False,
    ),
    Column(
        "discipline_id",
        mysql.INTEGER(),
        ForeignKey(
            "disciplines.id",
            name="FK_study_program_disciplines_disciplines_discipline_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
        autoincrement=False,
    ),
    Index("IX_study_program_disciplines_discipline_id", "discipline_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "user_role",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column(
        "user_id",
        mysql.INTEGER(),
        ForeignKey("users.id", name="user_role_ibfk_1", ondelete="CASCADE"),
    ),
    Column(
        "role_id",
        mysql.INTEGER(),
        ForeignKey("roles.id", name="user_role_ibfk_2", ondelete="CASCADE"),
    ),
    Index("role_id", "role_id"),
    Index("user_id1", "user_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "user_role_changes",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column(
        "user_id",
        mysql.INTEGER(),
        ForeignKey("users.id", name="FK_user_role_changes_users_user_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("previous_roles", mysql.VARCHAR(500)),
    Column("new_roles", mysql.VARCHAR(500), nullable=False),
    Column("reason", mysql.VARCHAR(1000)),
    Column("changed_by_user_id", mysql.INTEGER()),
    Column("changed_by_name", mysql.VARCHAR(255), nullable=False),
    Column("changed_at", mysql.DATETIME(fsp=6), nullable=False),
    Index("ix_user_role_changes_user_changed", "user_id", "changed_at"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "group_participation_decisions",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column(
        "study_program_id",
        mysql.INTEGER(),
        ForeignKey(
            "study_programs.id",
            name="FK_group_participation_decisions_study_programs_study_program_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    ),
    Column(
        "semester_id",
        mysql.INTEGER(),
        ForeignKey(
            "semesters.id",
            name="FK_group_participation_decisions_semesters_semester_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    ),
    Column(
        "recommended_group_id",
        mysql.INTEGER(),
        ForeignKey(
            "study_groups.id",
            name="FK_group_participation_decisions_study_groups_recommended_group~",
            ondelete="RESTRICT",
        ),
    ),
    Column(
        "selected_group_id",
        mysql.INTEGER(),
        ForeignKey(
            "study_groups.id",
            name="FK_group_participation_decisions_study_groups_selected_group_id",
            ondelete="RESTRICT",
        ),
    ),
    Column("reason", mysql.VARCHAR(1000)),
    Column(
        "decided_by_user_id",
        mysql.INTEGER(),
        ForeignKey(
            "users.id",
            name="FK_group_participation_decisions_users_decided_by_user_id",
            ondelete="SET NULL",
        ),
    ),
    Column("decided_at", mysql.DATETIME(fsp=6), nullable=False),
    Column("course", mysql.INTEGER()),
    Index("IX_group_participation_decisions_decided_by_user_id", "decided_by_user_id"),
    Index("IX_group_participation_decisions_recommended_group_id", "recommended_group_id"),
    Index("IX_group_participation_decisions_selected_group_id", "selected_group_id"),
    Index("IX_group_participation_decisions_semester_id", "semester_id"),
    Index(
        "IX_group_participation_decisions_study_program_id_semester_id_c~",
        "study_program_id",
        "semester_id",
        "course",
        unique=True,
    ),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "orders",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column("number", mysql.VARCHAR(50)),
    Column("name", mysql.VARCHAR(255), nullable=False),
    Column("order_date", mysql.DATE(), nullable=True),
    Column(
        "semester_id",
        mysql.INTEGER(),
        ForeignKey("semesters.id", name="orders_semester_fk", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column(
        "group_id",
        mysql.INTEGER(),
        ForeignKey("study_groups.id", name="orders_group_fk", ondelete="RESTRICT"),
    ),
    Column("education_control_department_head", mysql.VARCHAR(200), nullable=False),
    Column("educational_methodical_center_head", mysql.VARCHAR(200), nullable=False),
    Column("inspection_summary_deadline", mysql.DATE(), nullable=False),
    Column("survey_summary_deadline", mysql.DATE(), nullable=False),
    Column("paper_report_deadline", mysql.DATE()),
    Column("electronic_report_deadline", mysql.DATE(), nullable=False),
    Column("testing_start_date", mysql.DATE(), nullable=False),
    Column("testing_end_date", mysql.DATE(), nullable=False),
    Column("survey_start_date", mysql.DATE()),
    Column("survey_end_date", mysql.DATE()),
    Column("preparation_start_date", mysql.DATE()),
    Column("preparation_end_date", mysql.DATE()),
    Column("results_processing_start_date", mysql.DATE()),
    Column("file_key", mysql.VARCHAR(255), nullable=False),
    Column("file_size", mysql.BIGINT(), nullable=False),
    Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
    Column(
        "created_by_user_id",
        mysql.INTEGER(),
        ForeignKey("users.id", name="orders_created_by_fk", ondelete="SET NULL"),
    ),
    Column("status", mysql.VARCHAR(16), nullable=False, server_default=text("'issued'")),
    Column("creation_token", mysql.VARCHAR(32)),
    Column("online_seminar_date", mysql.DATE()),
    Column(
        "requires_paper_reports",
        mysql.TINYINT(display_width=1),
        nullable=False,
        server_default=text("'1'"),
    ),
    Column("testing_stage_end_date", mysql.DATE()),
    Column("testing_stage_start_date", mysql.DATE()),
    Index("IX_orders_created_by_user_id", "created_by_user_id"),
    Index("IX_orders_creation_token", "creation_token", unique=True),
    Index("IX_orders_group_id", "group_id"),
    Index("IX_orders_number", "number", unique=True),
    Index("IX_orders_semester_id", "semester_id"),
    CheckConstraint("(`status` in ('draft','issued'))", name="CK_orders_status"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "recommendation_history",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column(
        "recommended_at",
        mysql.DATETIME(fsp=6),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP(6)"),
    ),
    Column(
        "user_id",
        mysql.INTEGER(),
        ForeignKey("users.id", name="FK_recommendation_history_users_user_id", ondelete="SET NULL"),
    ),
    Column(
        "semester_id",
        mysql.INTEGER(),
        ForeignKey(
            "semesters.id",
            name="FK_recommendation_history_semesters_semester_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    ),
    Column(
        "study_group_id",
        mysql.INTEGER(),
        ForeignKey(
            "study_groups.id",
            name="FK_recommendation_history_study_groups_study_group_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    ),
    Column("author", mysql.VARCHAR(16), nullable=False, server_default=text("'manual'")),
    Index("IX_recommendation_history_semester_id", "semester_id"),
    Index("IX_recommendation_history_user_id", "user_id"),
    Index("UX_recommendation_history_group_semester", "study_group_id", "semester_id", unique=True),
    CheckConstraint(
        "(`author` in ('automatic','manual'))", name="CK_recommendation_history_author"
    ),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "report_assessment_results",
    metadata,
    Column(
        "report_id",
        mysql.INTEGER(),
        ForeignKey("reports.id", name="report_assessment_results_report_fk", ondelete="CASCADE"),
        primary_key=True,
        autoincrement=False,
    ),
    Column("student_number", mysql.INTEGER(), primary_key=True, autoincrement=False),
    Column("student_name", mysql.VARCHAR(255), nullable=False),
    Column("assessment_value", mysql.VARCHAR(100), nullable=False),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "students",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column(
        "user_id",
        mysql.INTEGER(),
        ForeignKey("users.id", name="students_ibfk_1", ondelete="CASCADE"),
        nullable=False,
    ),
    Column(
        "group_id",
        mysql.INTEGER(),
        ForeignKey("study_groups.id", name="students_ibfk_2", ondelete="CASCADE"),
        nullable=False,
    ),
    Index("group_id", "group_id"),
    Index("user_id", "user_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "testing",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column(
        "group_id",
        mysql.INTEGER(),
        ForeignKey("study_groups.id", name="testing_ibfk_1", ondelete="CASCADE"),
        nullable=False,
    ),
    Column(
        "discipline_id",
        mysql.INTEGER(),
        ForeignKey("disciplines.id", name="testing_ibfk_2", ondelete="CASCADE"),
    ),
    Column(
        "semester_id",
        mysql.INTEGER(),
        ForeignKey("semesters.id", name="testing_ibfk_4", ondelete="CASCADE"),
    ),
    Column("scheduled_date", mysql.DATETIME(fsp=6)),
    Column("scheduled_time", mysql.TIME()),
    Column("status", mysql.VARCHAR(50)),
    Column("result_of_testing", mysql.TEXT()),
    Column(
        "report_id",
        mysql.INTEGER(),
        ForeignKey("reports.id", name="testing_ibfk_3", ondelete="CASCADE"),
    ),
    Column("lms_url", mysql.VARCHAR(2048)),
    Column("room", mysql.VARCHAR(255)),
    Column("is_in_person", mysql.TINYINT(display_width=1)),
    Column("selection_period_end", mysql.DATE()),
    Column("selection_period_start", mysql.DATE()),
    Column("scheduled_pair", mysql.INTEGER()),
    Column("external_request_sent_at", mysql.DATETIME(fsp=6)),
    Column(
        "recommendation_history_id",
        mysql.INTEGER(),
        ForeignKey(
            "recommendation_history.id",
            name="FK_testing_recommendation_history_recommendation_history_id",
            ondelete="RESTRICT",
        ),
    ),
    Column(
        "group_participation_decision_id",
        mysql.INTEGER(),
        ForeignKey(
            "group_participation_decisions.id",
            name="FK_testing_group_participation_decisions_group_participation_de~",
            ondelete="RESTRICT",
        ),
    ),
    Column("recommended_date", mysql.DATE()),
    Column("recommended_pair", mysql.INTEGER()),
    Index("IX_testing_group_participation_decision_id", "group_participation_decision_id"),
    Index("IX_testing_recommendation_history_id", "recommendation_history_id"),
    Index("IX_testing_semester_id", "semester_id"),
    Index("discipline_id2", "discipline_id"),
    Index("group_id1", "group_id"),
    Index("report_id", "report_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "testing_changes",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column(
        "testing_id",
        mysql.INTEGER(),
        ForeignKey("testing.id", name="FK_testing_changes_testing_testing_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("action", mysql.VARCHAR(32), nullable=False),
    Column("previous_value", mysql.VARCHAR(255)),
    Column("new_value", mysql.VARCHAR(255)),
    Column("reason", mysql.VARCHAR(1000), nullable=False),
    Column("changed_by_user_id", mysql.INTEGER()),
    Column("changed_by_name", mysql.VARCHAR(255), nullable=False),
    Column("changed_at", mysql.DATETIME(fsp=6), nullable=False),
    Index("ix_testing_changes_testing_changed", "testing_id", "changed_at"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "testing_student_results",
    metadata,
    Column(
        "testing_id",
        mysql.INTEGER(),
        ForeignKey("testing.id", name="testing_student_results_testing_fk", ondelete="CASCADE"),
        primary_key=True,
        autoincrement=False,
    ),
    Column("student_number", mysql.INTEGER(), primary_key=True, autoincrement=False),
    Column("student_name", mysql.VARCHAR(255), nullable=False),
    Column("result_value", mysql.VARCHAR(100), nullable=False),
    Column("source_system", mysql.VARCHAR(32), nullable=False),
    Column("retrieved_at", mysql.DATETIME(fsp=6), nullable=False),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "testing_teacher_approval",
    metadata,
    Column(
        "testing_id",
        mysql.INTEGER(),
        ForeignKey(
            "testing.id", name="FK_testing_teacher_approval_testing_testing_id", ondelete="CASCADE"
        ),
        primary_key=True,
        autoincrement=False,
    ),
    Column(
        "teacher_id",
        mysql.INTEGER(),
        ForeignKey(
            "users.id", name="FK_testing_teacher_approval_users_teacher_id", ondelete="CASCADE"
        ),
        primary_key=True,
        autoincrement=False,
    ),
    Column("status", mysql.VARCHAR(20)),
    Column("comment", mysql.VARCHAR(1000)),
    Column("responded_at", mysql.DATETIME(fsp=6)),
    Index("teacher_id1", "teacher_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

Table(
    "workflow_notifications",
    metadata,
    Column("id", mysql.INTEGER(), primary_key=True),
    Column(
        "recipient_user_id",
        mysql.INTEGER(),
        ForeignKey(
            "users.id", name="FK_workflow_notifications_users_recipient_user_id", ondelete="CASCADE"
        ),
    ),
    Column(
        "recipient_department_id",
        mysql.INTEGER(),
        ForeignKey(
            "departments.id",
            name="FK_workflow_notifications_departments_recipient_department_id",
            ondelete="CASCADE",
        ),
    ),
    Column(
        "testing_id",
        mysql.INTEGER(),
        ForeignKey(
            "testing.id", name="FK_workflow_notifications_testing_testing_id", ondelete="CASCADE"
        ),
    ),
    Column("type", mysql.VARCHAR(50), nullable=False),
    Column("title", mysql.VARCHAR(200), nullable=False),
    Column("message", mysql.VARCHAR(1000), nullable=False),
    Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
    Column("read_at", mysql.DATETIME(fsp=6)),
    Index("IX_workflow_notifications_testing_id", "testing_id"),
    Index(
        "ix_workflow_notifications_department_read_created",
        "recipient_department_id",
        "read_at",
        "created_at",
    ),
    Index(
        "ix_workflow_notifications_user_read_created", "recipient_user_id", "read_at", "created_at"
    ),
    Index("recipient_department_id", "recipient_department_id"),
    Index("recipient_user_id", "recipient_user_id"),
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)

EF_MIGRATIONS = (
    "20260302170619_InitialCreate",
    "20260908121307_SemesterUpdate",
    "20260908180141_AddNullableVars",
    "20260914225000_AddUserExternalIdAndTokens",
    "20260924231747_AddNullableTestingVars",
    "20260927095608_AddDocumentReview",
    "20261005032430_AddTestingRoomAndLmsUrl",
    "20261012221303_AddOrders",
    "20261018134812_AddTestingDeliveryMode",
    "20261018140000_RepairLegacyOrderColumns",
    "20261018171428_MakeOrderGroupOptional",
    "20261018220457_AddGroupsTestingPlanning",
    "20261019003644_FixTestingSemesterForeignKey",
    "20261019004804_AddTeacherTestingApproval",
    "20261019101148_AddOrderStatus",
    "20261019222129_AddTestingSelectionPeriod",
    "20261019224355_AddTestingPairAndNotifications",
    "20261020094828_AddTestingExternalRequest",
    "20261024211058_ConsolidateLprPlanningAndOrders",
    "20261103121204_AddTestingChanges",
    "20261103121616_AddUserDepartmentAndLastLogin",
    "20261103121854_AddUserRoleChanges",
    "20261103122254_AddAuditLogs",
    "20261103122659_AddSystemLogs",
    "20261103123133_AddSystemSettings",
    "20261108233329_AddHodGroupParticipation",
    "20261115173300_AddStudentListFormationPeriod",
    "20261118231136_AddStudyProgramDisciplines",
    "20261125132255_AddTestingRecommendedTime",
    "20261202125303_AddGroupTestingEligibilityAndCourses",
    "20261202231913_RemoveStudyFormFromGroups",
    "20261207003145_AddReportAssessmentResults",
    "20261207003949_AddTestingStudentResults",
    "20261207004830_AddAnalyticalReportDocuments",
    "20261207021924_AddHistoricalReportAggregateData",
)
