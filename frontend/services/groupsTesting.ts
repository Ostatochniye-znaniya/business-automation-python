import { API, responseError } from "@/lib/api";

export type PlanningAuthor = "automatic" | "manual";

export interface TestingSemester {
  id: number;
  semesterYear: number;
  semesterPart: 1 | 2;
  period: "past" | "current" | "future";
}

export interface TestingHistoryCell {
  semesterId: number;
  completed: boolean | null;
}

export interface PlannedTestingCell {
  semesterId: number;
  planned: boolean;
  author: PlanningAuthor | null;
  editable: boolean;
  restrictionReason: string | null;
}

export interface TestingGroup {
  groupId: number;
  groupNumber: string;
  course: number | null;
  testingHistory: TestingHistoryCell[];
  plannedTestings: PlannedTestingCell[];
  isActive?: boolean;
}

export interface ParticipationDecision {
  recommendedGroupId: number | null;
  selectedGroupId: number | null;
  reason: string | null;
  decidedAt: string;
}

export interface TestingStudyProgram {
  studyProgramId: number;
  course: number;
  studyProgramName: string;
  cypherOfTheDirection: string | null;
  facultyId: number | null;
  facultyName: string | null;
  groups: TestingGroup[];
  participationDecision?: ParticipationDecision | null;
}

export type PlanningCohort = Pick<TestingStudyProgram, "studyProgramId" | "course">;
export const planningCohortKey = ({ studyProgramId, course }: PlanningCohort): string => `${studyProgramId}:${course}`;

export interface GroupsTestingResponse {
  currentSemesterId: number;
  version: number;
  requiresRecalculation: boolean;
  semesters: TestingSemester[];
  studyPrograms: TestingStudyProgram[];
  studentListFormationPeriod?: StudentListFormationPeriod | null;
}

export interface StudentListFormationPeriod {
  startDate: string;
  endDate: string;
}

export interface GroupsTestingChange {
  groupId: number;
  semesterId: number;
  planned: boolean;
}

export interface UpdateGroupsTestingRequest {
  currentSemesterId: number;
  version: number;
  changes: GroupsTestingChange[];
  studentListFormationPeriod?: StudentListFormationPeriod;
}

export interface GroupsTestingFilters {
  facultyId?: number;
  cypherOfTheDirection?: string;
}

type JsonObject = Record<string, unknown>;
const isObject = (value: unknown): value is JsonObject =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const isId = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value) && value > 0;
const isNullableString = (value: unknown): value is string | null =>
  value === null || typeof value === "string";

function invalidResponse(): never {
  throw new Error("Сервер вернул некорректные данные плана тестирований");
}

// Проверяем контракт, чтобы отсутствие editable не превращалось в разрешение.
export function parseGroupsTestingResponse(value: unknown): GroupsTestingResponse {
  if (!isObject(value) || !isId(value.currentSemesterId)
    || typeof value.version !== "number" || !Number.isSafeInteger(value.version) || value.version < 0
    || typeof value.requiresRecalculation !== "boolean"
    || !Array.isArray(value.semesters) || !Array.isArray(value.studyPrograms)) {
    return invalidResponse();
  }
  const period = value.studentListFormationPeriod;
  if (period !== undefined && period !== null) {
    const isDate = (date: unknown): date is string => {
      if (typeof date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(date) || date.startsWith("0000-")) return false;
      const parsed = new Date(`${date}T00:00:00Z`);
      return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === date;
    };
    if (!isObject(period) || !isDate(period.startDate) || !isDate(period.endDate) || period.endDate < period.startDate)
      return invalidResponse();
  }

  const semesterIds = new Set<number>();
  const pastIds = new Set<number>();
  const planningSemesterIds = new Set<number>();
  const futureIds = new Set<number>();

  for (const semester of value.semesters) {
    if (!isObject(semester) || !isId(semester.id) || semesterIds.has(semester.id)
      || !isId(semester.semesterYear)
      || (semester.semesterPart !== 1 && semester.semesterPart !== 2)
      || !["past", "current", "future"].includes(String(semester.period))) {
      return invalidResponse();
    }
    semesterIds.add(semester.id);
    if (semester.period === "past") pastIds.add(semester.id);
    else planningSemesterIds.add(semester.id);
    if (semester.period === "future") futureIds.add(semester.id);
  }

  const current = value.semesters.filter((semester) => semester.period === "current");
  if (current.length !== 1 || current[0].id !== value.currentSemesterId
    || futureIds.size !== 2 || pastIds.size !== 8) return invalidResponse();

  const cohorts = new Set<string>();
  const groupIds = new Set<number>();

  for (const program of value.studyPrograms) {
    if (!isObject(program) || !isId(program.studyProgramId)
      || !isId(program.course)
      || typeof program.studyProgramName !== "string"
      || !isNullableString(program.cypherOfTheDirection)
      || !(program.facultyId === null || isId(program.facultyId))
      || !isNullableString(program.facultyName) || !Array.isArray(program.groups)) {
      return invalidResponse();
    }
    const key = planningCohortKey({ studyProgramId: program.studyProgramId, course: program.course });
    if (cohorts.has(key)) return invalidResponse();
    cohorts.add(key);
    const decision = program.participationDecision;
    if (decision !== undefined && decision !== null && (!isObject(decision)
      || !(decision.recommendedGroupId === null || isId(decision.recommendedGroupId))
      || !(decision.selectedGroupId === null || isId(decision.selectedGroupId))
      || !isNullableString(decision.reason) || typeof decision.decidedAt !== "string")) return invalidResponse();
    const occupiedSemesters = new Set<number>();

    for (const group of program.groups) {
      if (!isObject(group) || !isId(group.groupId) || groupIds.has(group.groupId)
        || typeof group.groupNumber !== "string"
        || !(group.isActive === undefined || typeof group.isActive === "boolean")
        || group.course !== program.course
        || !Array.isArray(group.testingHistory) || !Array.isArray(group.plannedTestings)) {
        return invalidResponse();
      }
      groupIds.add(group.groupId);
      const historyIds = new Set<number>();
      for (const cell of group.testingHistory) {
        if (!isObject(cell) || !isId(cell.semesterId)
          || !pastIds.has(cell.semesterId) || historyIds.has(cell.semesterId)
          || !(cell.completed === null || typeof cell.completed === "boolean")) {
          return invalidResponse();
        }
        historyIds.add(cell.semesterId);
      }

      const planningIds = new Set<number>();
      for (const cell of group.plannedTestings) {
        if (!isObject(cell) || !isId(cell.semesterId)
          || !planningSemesterIds.has(cell.semesterId) || planningIds.has(cell.semesterId)
          || typeof cell.planned !== "boolean" || typeof cell.editable !== "boolean"
          || !(cell.author === null || cell.author === "automatic" || cell.author === "manual")
          || !isNullableString(cell.restrictionReason)
          || (cell.planned && cell.author === null)
          || (!cell.planned && cell.author !== null)) return invalidResponse();
        planningIds.add(cell.semesterId);
        if (cell.planned) {
          if (occupiedSemesters.has(cell.semesterId)) return invalidResponse();
          occupiedSemesters.add(cell.semesterId);
        }
      }
      if (historyIds.size !== pastIds.size || planningIds.size !== planningSemesterIds.size) return invalidResponse();
    }
  }

  return value as unknown as GroupsTestingResponse;
}

async function readError(response: Response, fallback: string) {
  return new Error(await responseError(response, fallback));
}

export const testingHistoryTemplateUrl = `${API}/planning/history/template`;

export type TestingHistoryImportResult = { added: number; skipped: number };

export async function importTestingHistory(file: File): Promise<TestingHistoryImportResult> {
  const body = new FormData();
  body.set("file", file);
  const response = await fetch(`${API}/planning/history`, { method: "POST", body });
  if (!response.ok) throw await readError(response, "Не удалось загрузить историю тестирований");
  return await response.json() as TestingHistoryImportResult;
}

export async function getGroupsTesting(
  filters: GroupsTestingFilters = {},
  signal?: AbortSignal,
): Promise<GroupsTestingResponse | null> {
  const query = new URLSearchParams();
  if (filters.facultyId !== undefined) query.set("facultyId", String(filters.facultyId));
  if (filters.cypherOfTheDirection) query.set("cypherOfTheDirection", filters.cypherOfTheDirection);
  const suffix = query.size ? `?${query}` : "";
  const response = await fetch(`${API}/planning${suffix}`, {
    cache: "no-store",
    signal,
  });
  if (response.status === 204) return null;
  if (!response.ok) throw await readError(response, "Не удалось загрузить план тестирований");
  return parseGroupsTestingResponse(await response.json());
}

export async function autoFillPlannedTestings(): Promise<GroupsTestingResponse> {
  const response = await fetch(`${API}/planning/autofill`, {
    method: "POST",
    cache: "no-store",
  });
  if (!response.ok) throw await readError(response, "Не удалось выполнить автоматический подбор");
  return parseGroupsTestingResponse(await response.json());
}

export async function updateGroupsTesting(data: UpdateGroupsTestingRequest): Promise<GroupsTestingResponse> {
  const response = await fetch(`${API}/planning`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  if (!response.ok) throw await readError(response, "Не удалось сохранить выбранные тестирования");
  return parseGroupsTestingResponse(await response.json());
}
