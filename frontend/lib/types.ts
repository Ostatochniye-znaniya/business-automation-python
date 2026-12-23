export interface User {
  id: number;
  full_name: string;
  email: string | null;
  external_id: string | null;
  role: string;
  department_id: number | null;
  position: string | null;
  is_active: boolean;
}
export interface Period {
  id: number;
  name: string;
  academic_year: string;
  semester: number;
  start_date: string;
  end_date: string;
  status: string;
  paper_reports_required: boolean;
}
export interface OrderCalendar {
  period_id: number;
  order_id: number | null;
  status: "Сроки утверждены" | "Сроки не утверждены";
  preparation_start_date: string | null;
  preparation_end_date: string | null;
  testing_start_date: string | null;
  testing_end_date: string | null;
  analysis_end_date: string | null;
  electronic_report_deadline: string | null;
  paper_reports_required: boolean | null;
  paper_report_deadline: string | null;
}
export const closureReasons = {
  RESULTS_INCOMPLETE: "Ведомость не завершена",
  ELECTRONIC_NOT_APPROVED: "Электронный отчёт не принят",
  PAPER_NOT_APPROVED: "Обязательный бумажный отчёт не принят",
};
export interface PeriodClosureSummary {
  period_id: number;
  period_name: string;
  period_status: string;
  paper_reports_required: boolean;
  total_checks: number;
  complete_checks: number;
  results_pending: number;
  electronic_pending: number;
  paper_pending: number;
  pending_checks: {
    knowledge_test_id: number;
    group_name: string;
    discipline_name: string;
    reasons: (keyof typeof closureReasons)[];
  }[];
}
export interface Department {
  id: number;
  name: string;
  parent_id: number | null;
  type: string;
  short_name: string | null;
}
export interface Group {
  id: number;
  name: string;
  department_id: number | null;
  study_program_id: number | null;
  admission_year: number | null;
  external_id: string | null;
}
export interface Discipline {
  id: number;
  name: string;
  department_id: number | null;
}
export interface KnowledgeTest {
  id: number;
  period_id: number;
  group_id: number;
  discipline_id: number;
  teacher_id: number | null;
  scheduled_at: string | null;
  room: string | null;
  status: string;
  agreement_status: string;
  agreement_comment: string | null;
  assignments: { teacher_id: number; start_date: string | null; end_date: string | null; scheduled_at: string | null; agreement_status: string; agreement_comment: string | null }[];
}
export type AssessmentType = "EXAM" | "CREDIT" | "GRADED_CREDIT";

export interface ReportRow {
  knowledge_test_id: number;
  report_id: number | null;
  period_id: number;
  period_name: string;
  group_id: number;
  group_name: string;
  faculty_id: number | null;
  faculty_name: string | null;
  department_id: number | null;
  department_name: string | null;
  discipline_id: number;
  discipline_name: string;
  teacher_name: string | null;
  previous_teacher_name: string | null;
  assessment_type?: AssessmentType | null;
  electronic_status: string;
  electronic_comment: string | null;
  paper_status: string;
  paper_comment: string | null;
  paper_reports_required: boolean;
  final_status: string;
  electronic_submitted: boolean;
  paper_submitted: boolean | null;
  all_submitted: boolean;
  has_file: boolean;
  total_students: number;
  participated_students: number;
  participation_percentage: number;
  at_least_half_participated: boolean;
}
export const roles: Record<string, string> = {
  ADMIN: "Администратор",
  LPR: "ЛПР",
  DEPARTMENT_HEAD: "Декан / директор института",
  DEPARTMENT_RESPONSIBLE: "Ответственный факультета",
  CHAIR_HEAD: "Заведующий кафедрой",
  TEACHER: "Преподаватель",
  GUEST: "Гость",
};
export const statuses: Record<string, string> = {
  MISSING: "Не сдан",
  DRAFT: "Черновик",
  SUBMITTED: "Требует проверки",
  APPROVED: "Одобрен",
  REJECTED: "На доработке",
  NOT_REQUIRED: "Не требуется",
  COMPLETE: "Всё сдано",
  PENDING: "Не всё сдано",
  PROPOSED: "Ожидает согласования",
  AGREED: "Согласовано",
  PLANNED: "Запланировано",
  IN_PROGRESS: "Идёт проверка",
  COMPLETED: "Завершено",
  CANCELLED: "Отменено",
};
export const isManager = (user: User | null) =>
  !!user && ["ADMIN", "LPR"].includes(user.role);
export function homeFor(role: string) {
  return (
    (
      {
        ADMIN: "/lpr/statistics",
        LPR: "/lpr/statistics",
        DEPARTMENT_HEAD: "/dof/documents",
        DEPARTMENT_RESPONSIBLE: "/rod/schedule",
        CHAIR_HEAD: "/hod/groups",
        TEACHER: "/teacher/dates",
      } as Record<string, string>
    )[role] || "/guest"
  );
}

export type Order = {
  id?: number;
  title: string;
  number: string | null;
  year: string;
  semester: string;
  date: string;
  draft: boolean;
  period_id: number | null;
  details: Record<string, string>;
};

export type Summary = {
  id: number;
  faculty_id: number;
  name: string;
  groups: { required: number; actual: number };
  disciplines: { required: number; actual: number };
  reports: {
    electronic_submitted: number;
    electronic_with_issues: number;
    paper_submitted: number;
    paper_with_issues: number;
  };
  all_submitted: boolean;
};

type Attendance = {
  passed: number;
  absent: number;
  not_admitted: number;
};

export type GroupStatistics = Attendance & {
  id: number;
  name: string;
  student_count: number;
  check_count: number;
  checks: (Attendance & {
    id: number;
    discipline_name: string;
  })[];
};

export type FacultyStatistics = {
  programs: {
    id: number;
    name: string;
    code: string | null;
    groups: GroupStatistics[];
  }[];
};

export type AccessRequest = {
  id: number;
  user_id: number;
  requested_role: string;
  reason: string;
  status: string;
};

export type Audit = {
  id: number;
  actor_id: number;
  created_at: string;
  action: string;
  entity_id: number | null;
};

export type RoleChange = {
  actor_name: string;
  created_at: string;
  previous_role: string;
  new_role: string;
};

export const periodStatuses = { DRAFT: "Черновик", OPEN: "Открыт", CLOSED: "Закрыт" };

export type AdminCheck = {
  id: number;
  group_name: string;
  discipline_name: string;
  period_name: string;
  period_status: keyof typeof periodStatuses;
  teacher_name: string | null;
  scheduled_at: string | null;
  room: string | null;
  status: string;
  agreement_status: string;
  agreement_comment: string | null;
  electronic_status: string;
  electronic_comment: string | null;
  paper_status: string;
  paper_comment: string | null;
  stage: string;
};

export type Change = {
  group_id: number;
  period_id: number;
  recommended: boolean;
  expected_version: number;
};

export type Overview = Group & {
  education_level: "bachelor" | "specialist" | "master" | null;
  study_form: "full_time" | "part_time" | "extramural" | null;
  course: number | null;
  course_period_id: number | null;
  course_overridden: boolean;
  recommendations: {
    period_id: number;
    recommended: boolean;
    version: number;
  }[];
  enrolled_period_ids: number[];
  testings: {
    period_id: number;
    discipline_name: string;
    status: string;
    scheduled_at: string | null;
  }[];
};

export type Program = {
  id: number;
  name: string;
  code: string | null;
  faculty_id: number;
};

export type History = {
  period_name: string;
  changed_by_name: string;
  changed_at: string;
  recommended: boolean;
};

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  offset: number;
  limit: number;
}

export interface WorkflowNotification {
  id: number;
  testing_id: number | null;
  type: string;
  title: string;
  message: string;
  created_at: string;
  read_at: string | null;
}

export interface NotificationsResponse {
  items: WorkflowNotification[];
  unread_count: number;
}
