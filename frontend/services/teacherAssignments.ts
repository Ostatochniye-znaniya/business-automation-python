import { API, responseError } from "@/lib/api";
const API_BASE_URL = `${API}/testing`;

/**
 * own — дисциплина кафедры своего факультета, назначаем сами;
 * outgoing — дисциплина кафедры другого факультета, нужна заявка, назначает та кафедра;
 * incoming — заявка от кафедры другого факультета по дисциплине нашей кафедры, назначаем мы.
 */
export type TestingKind = 'own' | 'outgoing' | 'incoming';

/** pending — ещё не выбрал/не ответил; approved — выбрал время или подтвердил; rejected — отклонил. */
export type TeacherAssignmentStatus = 'pending' | 'approved' | 'rejected';

export type TeacherAssignment = {
    teacherId: number;
    teacherName: string | null;
    status: TeacherAssignmentStatus;
    comment: string | null;
    respondedAt: string | null;
};

export type DepartmentTesting = {
    testingId: number;
    groupId: number;
    groupName: string;
    groupDepartmentName: string | null;
    groupFacultyName: string | null;
    disciplineId: number;
    disciplineName: string;
    disciplineDepartmentName: string | null;
    kind: TestingKind;
    canManage: boolean;
    externalRequestSentAt: string | null;
    periodStart: string | null;
    periodEnd: string | null;
    /** Рекомендация зав. кафедрой: дата и пара заданы либо вместе, либо никак. */
    recommendedDate: string | null;
    recommendedPair: number | null;
    scheduledDate: string | null;
    scheduledTime: string | null;
    scheduledPair: number | null;
    teachers: TeacherAssignment[];
};

export type AvailableTeacher = {
    teacherId: number;
    teacherName: string | null;
};

export type PairSlot = {
    pairNumber: number;
    startsAt: string;
    endsAt: string;
};


async function request<T>(path: string, fallback: string, init?: RequestInit): Promise<T> {
    const res = await fetch(`${API_BASE_URL}${path}`, init);
    if (!res.ok) throw new Error(await responseError(res, fallback));
    return (await res.json()) as T;
}

export function getDepartmentTestings(): Promise<DepartmentTesting[]> {
    return request('', 'Не удалось загрузить список проверок');
}

export function getAvailableTeachers(testingId: number): Promise<AvailableTeacher[]> {
    return request(`/${testingId}/available-teachers`, 'Не удалось загрузить преподавателей');
}

export function getPairSlots(): Promise<PairSlot[]> {
    return request('/pair-slots', 'Не удалось загрузить сетку пар');
}

export type TimeRecommendation = {
    date: string;
    pairNumber: number;
};

/** Задаёт период проверки и рекомендацию (null — снять) и заменяет список назначенных преподавателей. */
export async function saveTeacherAssignments(
    testingId: number,
    periodStart: string,
    periodEnd: string,
    teacherIds: number[],
    recommendation: TimeRecommendation | null,
): Promise<void> {
    await request(`/${testingId}/teacher-assignments`, 'Не удалось сохранить назначение', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            periodStart,
            periodEnd,
            teacherIds,
            recommendedDate: recommendation?.date ?? null,
            recommendedPair: recommendation?.pairNumber ?? null,
        }),
    });
}

/** Заявка кафедре другого факультета; повторная отправка ничего не меняет. */
export async function sendExternalRequest(testingId: number): Promise<string> {
    const body = await request<{ externalRequestSentAt: string }>(
        `/${testingId}/external-request`,
        'Не удалось отправить заявку',
        { method: 'POST' },
    );
    return body.externalRequestSentAt;
}
