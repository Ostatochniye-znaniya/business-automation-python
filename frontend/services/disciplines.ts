import { API, responseError } from "@/lib/api";
const API_BASE_URL = `${API}/disciplines`;

/** Верхняя граница по ТЗ; фактический лимит группы приходит с бэка (maxDisciplines). */
export const MAX_DISCIPLINES_PER_GROUP = 2;

export type Discipline = {
    id: number;
    name: string;
    departmentId: number | null;
    departmentName: string | null;
    facultyId: number | null;
    facultyName: string | null;
    isInStudyProgram: boolean;
    locked: boolean;
};

export type DisciplineGroupRow = {
    id: number;
    group: string;
    programId: number;
    spec: string;
    directionCode: string | null;
    semesterId: number;
    semesterYear: number;
    semesterPart: number;
    availableDisciplinesCount: number;
    /** Сколько дисциплин можно выбрать (не больше двух и не больше числа тестирований группы). */
    maxDisciplines: number;
    disciplines: Discipline[];
};

type GroupDisciplinesResponse = {
    groupId: number;
    groupNumber: string;
    studyProgramId: number;
    studyProgramName: string | null;
    directionCode: string | null;
    semesterId: number;
    semesterYear: number;
    semesterPart: number;
    availableDisciplinesCount: number;
    maxDisciplines: number;
    disciplines: Discipline[];
};


export type Department = {
    id: number;
    name: string;
};

/** Кафедра текущего пользователя (заведующего кафедрой). */
export async function getDepartment(signal?: AbortSignal): Promise<Department> {
    const res = await fetch(`${API_BASE_URL}/department`, { signal, cache: 'no-store' });
    if (!res.ok) throw new Error(await responseError(res, 'Не удалось загрузить кафедру'));
    return (await res.json()) as Department;
}

/** Группы кафедры, выбранные для проверки в текущем семестре, со сводкой выбранных дисциплин. */
export async function getGroups(signal?: AbortSignal): Promise<DisciplineGroupRow[]> {
    const res = await fetch(`${API_BASE_URL}/groups`, { signal, cache: 'no-store' });
    if (!res.ok) throw new Error(await responseError(res, 'Не удалось загрузить список групп'));

    const data = (await res.json()) as GroupDisciplinesResponse[];
    return data.map(g => ({
        id: g.groupId,
        group: g.groupNumber,
        programId: g.studyProgramId,
        spec: g.studyProgramName ?? '—',
        directionCode: g.directionCode,
        semesterId: g.semesterId,
        semesterYear: g.semesterYear,
        semesterPart: g.semesterPart,
        availableDisciplinesCount: g.availableDisciplinesCount,
        maxDisciplines: g.maxDisciplines,
        disciplines: g.disciplines,
    }));
}

/** Дисциплины, из которых заведующий кафедрой выбирает для группы. */
export async function getAvailableDisciplines(groupId: number, signal?: AbortSignal): Promise<Discipline[]> {
    const res = await fetch(`${API_BASE_URL}/available/${groupId}`, { signal, cache: 'no-store' });
    if (!res.ok) throw new Error(await responseError(res, 'Не удалось загрузить список дисциплин'));
    return (await res.json()) as Discipline[];
}

/** Заменяет выбор дисциплин группы целиком. */
export async function saveGroupDisciplines(groupId: number, disciplineIds: number[], semesterId: number): Promise<void> {
    const res = await fetch(`${API_BASE_URL}/selection/${groupId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ disciplineIds, semesterId }),
    });
    if (!res.ok) throw new Error(await responseError(res, 'Не удалось сохранить выбор'));
}
