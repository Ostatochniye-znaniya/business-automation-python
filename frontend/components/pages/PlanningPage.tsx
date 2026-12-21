"use client";
import { useRef, useState } from "react";
import Page, { Notice } from "@/components/Page";
import Button from "@/components/button/Button";
import Dropdown from "@/components/dropdown/Dropdown";
import SearchSelect from "@/components/select/SearchSelect";
import Table from "@/components/table/Table";
import ScheduleSubmission from "./ScheduleSubmission";
import { useList, usePeriod, useAction } from "@/lib/hooks";
import { Department, Discipline, Group, KnowledgeTest, statuses, User } from "@/lib/types";
import { request, download } from "@/lib/api";
// The batch endpoints accept at most this many records.
const BATCH_LIMIT = 100;
// One value when every selected record has it, otherwise empty.
function common<T>(values: T[], empty: T): T {
  return values.length && values.every((value) => value === values[0]) ? values[0] : empty;
}
function checkSelection(ids: string[], missing: string) {
  if (!ids.length) throw new Error(missing);
  if (ids.length > BATCH_LIMIT) throw new Error(`Можно выбрать не больше ${BATCH_LIMIT} записей`);
}

type Participation = {
  participates: boolean | null;
  reason: string | null;
  discipline_ids: number[];
};

export default function PlanningPage({
  mode,
}: {
  mode: "groups" | "disciplines" | "teachers" | "dates" | "schedule";
}) {
  const periods = usePeriod(),
    tests = useList<KnowledgeTest>(
      periods.id ? `/workflow/testing?period_id=${periods.id}` : null,
    ),
    groups = useList<Group>("/groups"),
    disciplines = useList<Discipline>("/disciplines"),
    users = useList<User>("/users"),
    departments = useList<Department>("/departments");
  const eligible = useList<Group>(
    periods.id && ["groups", "disciplines"].includes(mode)
      ? `/workflow/eligible-groups?period_id=${periods.id}`
      : null,
  );
  const [groupIds, setGroupIds] = useState<string[]>([]),
    [first, setFirst] = useState(""),
    [second, setSecond] = useState(""),
    [participates, setParticipates] = useState<boolean | null>(null),
    [reason, setReason] = useState("");
  const [testIds, setTestIds] = useState<string[]>([]),
    // Changing the key remounts the search lists and clears their search text.
    [selectKey, setSelectKey] = useState(0),
    [teachers, setTeachers] = useState<number[]>([]),
    [date, setDate] = useState(""),
    [endDate, setEndDate] = useState(""),
    [room, setRoom] = useState(""),
    [approved, setApproved] = useState(true),
    [comment, setComment] = useState(""),
    [facultyId, setFacultyId] = useState("");
  const faculties = departments.data.filter(
    (unit) => unit.type === "FACULTY" || unit.type === "INSTITUTE",
  );
  const action = useAction(),
    name = (
      list: { id: number; name?: string; full_name?: string }[],
      id: number | null,
    ) =>
      list.find((row) => row.id === id)?.name ||
      list.find((row) => row.id === id)?.full_name ||
      "—";
  const active = tests.data.filter((row) => row.status !== "CANCELLED");
  const disciplineOptions = disciplines.data.map((row) => ({ value: String(row.id), label: row.name }));
  const tableRows = mode === "teachers"
    ? active.flatMap((test) => {
        if (!test.assignments?.length) return [test];
        return test.assignments.map((assignment) => ({
          ...test,
          teacher_id: assignment.teacher_id,
          scheduled_at: assignment.agreement_status === "AGREED" ? assignment.scheduled_at : null,
          agreement_status: assignment.agreement_status,
          agreement_comment: assignment.agreement_comment,
        }));
      })
    : active;
  const eligibleTeachers = useList<User>(
    // The list is the same for every check, so the first selected one is enough.
    testIds.length && (mode === "teachers" || mode === "schedule")
      ? `/workflow/testing/${testIds[0]}/eligible-teachers`
      : null,
  );
  const titles = {
    groups: "Выбор групп",
    disciplines: "Выбор дисциплин",
    teachers: "Выбор преподавателей",
    dates: "Согласование дат",
    schedule: "Составление графика",
  };
  const selectionRequest = useRef<AbortController | null>(null);
  const [loadState, setLoadState] = useState<"idle" | "pending" | "slow">("idle");
  const loading = loadState !== "idle";
  const [loadError, setLoadError] = useState("");

  function applySelection(ids: string[], decision?: Participation) {
    setGroupIds(ids);
    setParticipates(decision?.participates ?? null);
    setReason(decision?.participates != null ? decision.reason ?? "" : "");
    const previous = decision?.participates ? decision.discipline_ids : [];
    setFirst(String(previous[0] ?? ""));
    setSecond(String(previous[1] ?? ""));
  }

  // The previous decision is loaded only for a single group; several groups start empty.
  async function selectGroups(ids: string[]) {
    selectionRequest.current?.abort();
    setLoadError("");
    setLoadState(ids.length === 1 ? "pending" : "idle");
    if (ids.length !== 1) return applySelection(ids);
    const id = ids[0];
    const controller = new AbortController();
    selectionRequest.current = controller;
    const timer = setTimeout(() => {
      if (controller.signal.aborted) return;
      applySelection(ids);
      setLoadState("slow");
    }, 200);
    try {
      const result = await request<Participation>(
        `/workflow/participation?group_id=${id}&period_id=${periods.id}`,
        "GET", undefined, controller.signal,
      );
      if (controller.signal.aborted) return;
      applySelection(ids, result);
    } catch {
      if (controller.signal.aborted) return;
      applySelection(ids);
      setLoadError("Не удалось загрузить решение группы");
    } finally {
      clearTimeout(timer);
      if (!controller.signal.aborted) setLoadState("idle");
    }
  }
  function saved() {
    tests.reload();
    void selectGroups([]);
    setTestIds([]);
    setSelectKey((value) => value + 1);
  }
  function selectTests(ids: string[]) {
    setTestIds(ids);
    const chosen = active.filter((row) => ids.includes(String(row.id)));
    setTeachers(
      common(
        chosen.map((row) => (row.assignments || []).map((item) => item.teacher_id).sort((a, b) => a - b).join(",")),
        "",
      )
        .split(",")
        .filter(Boolean)
        .map(Number),
    );
    setDate(mode === "dates" ? "" : common(chosen.map((row) => row.assignments?.[0]?.start_date || ""), ""));
    setEndDate(common(chosen.map((row) => row.assignments?.[0]?.end_date || ""), ""));
    setRoom(common(chosen.map((row) => row.room || ""), ""));
  }
  async function saveSelection() {
    checkSelection(groupIds, "Выберите хотя бы одну группу");
    if (participates && (!first || !second)) throw new Error("Выберите первую и вторую дисциплину");
    await request("/workflow/participation/batch", "PUT", {
      group_ids: groupIds.map(Number),
      period_id: Number(periods.id),
      participates,
      discipline_ids: participates ? [Number(first), Number(second)] : [],
      reason: reason || null,
    });
    saved();
  }
  async function saveTests() {
    checkSelection(testIds, "Выберите хотя бы одну проверку");
    if (mode === "dates" && testIds.length === 1)
      await request(`/workflow/testing/${testIds[0]}/agreement`, "PUT", {
        approved,
        comment: comment || null,
        scheduled_at: approved && date ? new Date(date + "+03:00").toISOString() : null,
      });
    else if (mode === "dates")
      // A batch only confirms the time already proposed, so scheduled_at is not sent.
      await request("/workflow/testing/agreement/batch", "PUT", {
        testing_ids: testIds.map(Number),
        approved,
        comment: comment || null,
      });
    else
      await request("/workflow/testing/assignments/batch", "PUT", {
        testing_ids: testIds.map(Number),
        teacher_ids: teachers,
        start_date: date,
        end_date: endDate,
        room,
      });
    saved();
  }
  return (
    <Page title={titles[mode]}>
      <Notice text={action.notice} error={action.failed} />
      <Notice
        text={
          tests.error ||
          eligible.error ||
          groups.error ||
          users.error ||
          disciplines.error ||
          departments.error ||
          periods.error
        }
        error
      />
      <div className="filter-grid">
        <Dropdown
          label="Семестр"
          value={periods.id}
          onChange={(value) => {
            periods.setId(value);
            setTestIds([]);
            void selectGroups([]);
            setSelectKey((key) => key + 1);
          }}
          options={periods.data.map((row) => ({
            value: String(row.id),
            label: row.name,
          }))}
        />
      </div>
      {["groups", "disciplines"].includes(mode) && (
        <form
          className="form-grid"
          aria-busy={loading}
          onSubmit={(event) => {
            event.preventDefault();
            if (loading || participates === null) return;
            action.run(saveSelection);
          }}
        >
          <SearchSelect
            key={`groups-${selectKey}`}
            label="Рекомендованная группа"
            multiple
            disabled={eligible.loading || action.busy}
            value={groupIds}
            onChange={(ids) => void selectGroups(ids)}
            options={eligible.data.map((row) => ({ value: String(row.id), label: row.name }))}
          />
          {loadError && (
            <div role="alert">
              {loadError} <button type="button" onClick={() => selectGroups(groupIds)}>Повторить</button>
            </div>
          )}
          <label>
            Участие
            <select
              required
              inert={loading}
              disabled={!groupIds.length || loadState === "slow" || !!loadError}
              value={participates === null ? "" : String(participates)}
              onChange={(event) => setParticipates(event.target.value === "true")}
            >
              <option value="" disabled>
                {loadState === "slow" ? "Загрузка решения…" : "Решение не принято"}
              </option>
              <option value="true">Участвует</option>
              <option value="false">Не участвует</option>
            </select>
          </label>
          <SearchSelect
            key={`first-${selectKey}`}
            label="Первая дисциплина"
            disabled={loading || !participates}
            placeholder={participates ? "Выберите…" : "—"}
            value={participates ? first : ""}
            onChange={setFirst}
            options={disciplineOptions}
          />
          <SearchSelect
            key={`second-${selectKey}`}
            label="Вторая дисциплина"
            disabled={loading || !participates}
            placeholder={participates ? "Выберите…" : "—"}
            value={participates ? second : ""}
            onChange={setSecond}
            options={disciplineOptions}
          />
          <label>
            Комментарий
            <input
              inert={loading}
              disabled={participates === null}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          </label>
          <button className="btn btn-blue" inert={loading} disabled={action.busy || participates === null}>
            Сохранить выбор
          </button>
        </form>
      )}
      <Table
        data={tableRows}
        columns={[
          {
            header: "Группа",
            accessor: (row) => name(groups.data, row.group_id),
          },
          {
            header: "Дисциплина",
            accessor: (row) => name(disciplines.data, row.discipline_id),
          },
          {
            header: "Преподаватель",
            accessor: (row) => mode !== "teachers" && row.assignments?.length
              ? row.assignments.map((item) => name(users.data, item.teacher_id)).join(", ")
              : name(users.data, row.teacher_id),
          },
          {
            header: "Дата / время (Москва)",
            accessor: (row) =>
              row.scheduled_at
                ? new Date(row.scheduled_at + "Z").toLocaleString("ru-RU", {
                    timeZone: "Europe/Moscow",
                  })
                : "Не назначено",
          },
          { header: "Аудитория", accessor: (row) => row.room || "—" },
          {
            header: "Согласование",
            accessor: (row) =>
              mode === "teachers" && row.assignments?.length && row.agreement_status === "REJECTED"
                ? "Отказ"
                : statuses[row.agreement_status],
          },
          {
            header: "Комментарий",
            accessor: (row) => row.agreement_comment || "—",
          },
        ]}
      />
      {["teachers", "dates", "schedule"].includes(mode) && (
        <form
          className="form-grid"
          onSubmit={(event) => {
            event.preventDefault();
            action.run(saveTests);
          }}
        >
          <SearchSelect
            key={`tests-${selectKey}`}
            label="Проверка"
            multiple
            value={testIds}
            onChange={selectTests}
            options={active.map((row) => ({
              value: String(row.id),
              label: `${name(groups.data, row.group_id)} — ${name(disciplines.data, row.discipline_id)}`,
            }))}
          />
          {mode === "dates" ? (
            <>
              <label>
                Решение
                <select
                  value={String(approved)}
                  onChange={(event) =>
                    setApproved(event.target.value === "true")
                  }
                >
                  <option value="true">Согласовать</option>
                  <option value="false">Отклонить</option>
                </select>
              </label>
              <label>
                Причина отклонения
                <input
                  required={!approved}
                  value={comment}
                  onChange={(event) => setComment(event.target.value)}
                />
              </label>
              {approved && testIds.length <= 1 && <label>Дата и время (Москва)<input required type="datetime-local" value={date} onChange={(event) => setDate(event.target.value)} /></label>}
              {testIds.length > 1 && (
                <p className="field-help">
                  При нескольких проверках подтверждается уже предложенное время; своё время предлагается по одной проверке
                </p>
              )}
            </>
          ) : (
            <>
              <label>
                Преподаватели
                <select
                  aria-label="Преподаватели"
                  required
                  multiple
                  size={5}
                  value={teachers.map(String)}
                  onChange={(event) => setTeachers(Array.from(event.target.selectedOptions, (option) => Number(option.value)))}
                >
                  {eligibleTeachers.data
                    .map((row) => (
                      <option key={row.id} value={row.id}>
                        {row.full_name}
                      </option>
                    ))}
                </select>
              </label>
              <label>
                Начало интервала
                <input
                  required
                  type="date"
                  value={date}
                  onChange={(event) => setDate(event.target.value)}
                />
              </label>
              <label>Конец интервала<input required type="date" min={date} value={endDate} onChange={(event) => setEndDate(event.target.value)} /></label>
              <label>
                Аудитория
                <input
                  required
                  value={room}
                  onChange={(event) => setRoom(event.target.value)}
                />
              </label>
            </>
          )}
          <button className="btn btn-blue" disabled={action.busy}>
            Сохранить
          </button>
        </form>
      )}
      <div className="form-grid">
        <Dropdown
          label="Факультет / институт для графика"
          value={facultyId}
          onChange={setFacultyId}
          openUpward
          options={faculties.map((unit) => ({
            value: String(unit.id),
            label: unit.name,
          }))}
        />
        <Button
          title="Скачать график PDF"
          color="btn-blue"
          disabled={
            !periods.id ||
            departments.loading ||
            !!departments.error ||
            !faculties.some((unit) => String(unit.id) === facultyId) ||
            action.busy
          }
          onClick={() =>
            action.run(() =>
              download(
                `/exports/schedule/${periods.id}.pdf?department_id=${encodeURIComponent(facultyId)}`,
                "schedule.pdf",
              ),
            )
          }
        />
      </div>
      {!departments.loading && !departments.error && faculties.length === 0 && (
        <p>Нет доступных факультетов или институтов для формирования графика.</p>
      )}
      {mode === "schedule" && <ScheduleSubmission key={periods.id} periodId={periods.id} />}
    </Page>
  );
}
