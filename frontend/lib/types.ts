export type User = {
  id: number;
  full_name: string;
  role: string;
  roleSlug: string;
  roleSlugs: string[];
  roles: string[];
  email: string | null;
  faculty_id: number | null;
  department_id: number | null;
};

export const closureReasons = {
  RESULTS_INCOMPLETE: "Ведомость не завершена",
  ELECTRONIC_NOT_APPROVED: "Электронный отчёт не принят",
  PAPER_NOT_APPROVED: "Обязательный бумажный отчёт не принят",
};
export interface PeriodClosureSummary {
  period_id: number;
  closed: boolean;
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
