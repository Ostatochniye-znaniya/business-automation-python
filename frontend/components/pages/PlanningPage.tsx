"use client";
import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import Page, { Notice } from "@/components/Page";
import Button from "@/components/button/Button";
import Capsule from "@/components/capsule/Capsule";
import Dropdown from "@/components/dropdown/Dropdown";
import Modal from "@/components/modal/Modal";
import Table from "@/components/table/Table";
import SegmentedToggle from "@/components/toggle/SegmentedToggle";
import ScheduleSubmission from "./ScheduleSubmission";
import { useList, usePeriod, useAction } from "@/lib/hooks";
import {
  Department,
  Discipline,
  Group,
  KnowledgeTest,
  statuses,
  User,
} from "@/lib/types";
import { request, download } from "@/lib/api";
import styles from "./PlanningPage.module.css";

type StatusFilter = "ALL" | "PROPOSED" | "AGREED" | "REJECTED";

function parseUtcIso(scheduledAt: string): Date {
  const hasZone = /(?:Z|[+-]\d{2}:\d{2})$/i.test(scheduledAt);
  return new Date(hasZone ? scheduledAt : `${scheduledAt}Z`);
}

function toMoscowInput(scheduledAt: string | null): string {
  if (!scheduledAt) return "";
  const ms = parseUtcIso(scheduledAt).getTime();
  if (Number.isNaN(ms)) return "";
  return new Date(ms + 3 * 3600_000).toISOString().slice(0, 16);
}

function formatMoscowDateTime(scheduledAt: string | null): string {
  if (!scheduledAt) return "Не назначено";
  const parsed = parseUtcIso(scheduledAt);
  if (Number.isNaN(parsed.getTime())) return scheduledAt;
  return parsed.toLocaleString("ru-RU", {
    timeZone: "Europe/Moscow",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatShortDate(isoDate: string | null): string {
  if (!isoDate) return "";
  const parts = isoDate.slice(0, 10).split("-");
  if (parts.length !== 3) return isoDate;
  return `${parts[2]}.${parts[1]}.${parts[0]}`;
}

function agreementCapsule(status: string) {
  if (status === "AGREED") {
    return <Capsule variant="success">Согласовано</Capsule>;
  }
  if (status === "PROPOSED") {
    return <Capsule variant="warning">Ожидает</Capsule>;
  }
  if (status === "REJECTED") {
    return <Capsule variant="danger">Отклонено</Capsule>;
  }
  return <Capsule>{statuses[status] || status}</Capsule>;
}

const TITLES = {
  groups: "Выбор групп",
  disciplines: "Выбор дисциплин",
  teachers: "Выбор преподавателей",
  dates: "Согласование дат",
  schedule: "Составление графика",
} as const;

export default function PlanningPage({
  mode,
}: {
  mode: "groups" | "disciplines" | "teachers" | "dates" | "schedule";
}) {
  const periods = usePeriod();
  const tests = useList<KnowledgeTest>(
    periods.id ? `/workflow/testing?period_id=${periods.id}` : null,
  );
  const groups = useList<Group>("/groups");
  const disciplines = useList<Discipline>("/disciplines");
  const users = useList<User>("/users");
  const departments = useList<Department>("/departments");
  const eligible = useList<Group>(
    periods.id && ["groups", "disciplines"].includes(mode)
      ? `/workflow/eligible-groups?period_id=${periods.id}`
      : null,
  );

  const action = useAction();
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("ALL");
  const [facultyId, setFacultyId] = useState("");
  const [savedNotice, setSavedNotice] = useState("");

  // Active modal state
  const [dateRow, setDateRow] = useState<KnowledgeTest | null>(null);
  const [decision, setDecision] = useState<"approve" | "reject">("approve");
  const [dateValue, setDateValue] = useState("");
  const [comment, setComment] = useState("");

  const [assignRow, setAssignRow] = useState<KnowledgeTest | null>(null);
  const [selectedTeachers, setSelectedTeachers] = useState<number[]>([]);
  const [periodStart, setPeriodStart] = useState("");
  const [periodEnd, setPeriodEnd] = useState("");
  const [room, setRoom] = useState("");

  const [selectionOpen, setSelectionOpen] = useState(false);
  const [groupId, setGroupId] = useState("");
  const [participates, setParticipates] = useState(true);
  const [firstDiscipline, setFirstDiscipline] = useState("");
  const [secondDiscipline, setSecondDiscipline] = useState("");
  const [reason, setReason] = useState("");

  const [modalError, setModalError] = useState("");
  const [modalBusy, setModalBusy] = useState(false);

  const eligibleTeachers = useList<User>(
    assignRow ? `/workflow/testing/${assignRow.id}/eligible-teachers` : null,
  );

  const faculties = departments.data.filter(
    (unit) => unit.type === "FACULTY" || unit.type === "INSTITUTE",
  );

  useEffect(() => {
    if (!facultyId && faculties.length > 0) {
      setFacultyId(String(faculties[0].id));
    }
  }, [facultyId, faculties]);

  const name = (
    list: { id: number; name?: string; full_name?: string }[],
    id: number | null,
  ) =>
    list.find((row) => row.id === id)?.name ||
    list.find((row) => row.id === id)?.full_name ||
    "—";

  const active = tests.data.filter((row) => row.status !== "CANCELLED");
  const showStatusFilters = ["dates", "teachers", "schedule"].includes(mode);

  const counts = {
    ALL: active.length,
    PROPOSED: active.filter((row) => row.agreement_status === "PROPOSED").length,
    AGREED: active.filter((row) => row.agreement_status === "AGREED").length,
    REJECTED: active.filter((row) => row.agreement_status === "REJECTED").length,
  };

  const visibleRows =
    showStatusFilters && statusFilter !== "ALL"
      ? active.filter((row) => row.agreement_status === statusFilter)
      : active;

  function openDateModal(row: KnowledgeTest) {
    setSavedNotice("");
    setModalError("");
    setDateRow(row);
    setDecision(row.agreement_status === "REJECTED" ? "reject" : "approve");
    setDateValue(toMoscowInput(row.scheduled_at));
    setComment(
      row.agreement_status === "REJECTED" ? row.agreement_comment || "" : "",
    );
  }

  function openAssignModal(row: KnowledgeTest) {
    setSavedNotice("");
    setModalError("");
    setAssignRow(row);
    setSelectedTeachers(row.assignments?.map((item) => item.teacher_id) || []);
    setPeriodStart(row.assignments?.[0]?.start_date || "");
    setPeriodEnd(row.assignments?.[0]?.end_date || "");
    setRoom(row.room || "");
  }

  function openSelectionModal(initialGroupId = "") {
    setSavedNotice("");
    setModalError("");
    setGroupId(initialGroupId);
    setParticipates(true);
    setReason("");
    if (initialGroupId) {
      const existing = active.filter(
        (row) => row.group_id === Number(initialGroupId),
      );
      setFirstDiscipline(String(existing[0]?.discipline_id || ""));
      setSecondDiscipline(String(existing[1]?.discipline_id || ""));
    } else {
      setFirstDiscipline("");
      setSecondDiscipline("");
    }
    setSelectionOpen(true);
  }

  function closeModals() {
    if (modalBusy) return;
    setDateRow(null);
    setAssignRow(null);
    setSelectionOpen(false);
    setModalError("");
  }

  async function submitDateModal(event: React.FormEvent) {
    event.preventDefault();
    if (!dateRow) return;
    const isApproved = decision === "approve";
    if (!isApproved && !comment.trim()) {
      setModalError("Укажите причину отклонения.");
      return;
    }
    setModalBusy(true);
    setModalError("");
    try {
      await request(`/workflow/testing/${dateRow.id}/agreement`, "PUT", {
        approved: isApproved,
        comment: isApproved ? null : comment.trim(),
        scheduled_at:
          isApproved && dateValue
            ? new Date(`${dateValue}+03:00`).toISOString()
            : null,
      });
      setDateRow(null);
      setSavedNotice(
        isApproved ? "Дата проверки согласована." : "Проверка отклонена.",
      );
      tests.reload();
    } catch (err) {
      setModalError(
        err instanceof Error ? err.message : "Не удалось сохранить решение",
      );
    } finally {
      setModalBusy(false);
    }
  }

  async function submitAssignModal(event: React.FormEvent) {
    event.preventDefault();
    if (!assignRow) return;
    if (selectedTeachers.length === 0) {
      setModalError("Выберите хотя бы одного преподавателя.");
      return;
    }
    setModalBusy(true);
    setModalError("");
    try {
      await request(`/workflow/testing/${assignRow.id}/assignments`, "PUT", {
        teacher_ids: selectedTeachers,
        start_date: periodStart,
        end_date: periodEnd,
        room: room.trim(),
      });
      setAssignRow(null);
      setSavedNotice("Преподаватели и период сохранены.");
      tests.reload();
    } catch (err) {
      setModalError(
        err instanceof Error ? err.message : "Не удалось сохранить назначение",
      );
    } finally {
      setModalBusy(false);
    }
  }

  async function submitSelectionModal(event: React.FormEvent) {
    event.preventDefault();
    if (!groupId || !periods.id) return;
    if (
      participates &&
      (!firstDiscipline ||
        !secondDiscipline ||
        firstDiscipline === secondDiscipline)
    ) {
      setModalError("Выберите две разные дисциплины.");
      return;
    }
    setModalBusy(true);
    setModalError("");
    try {
      await request("/workflow/participation", "PUT", {
        group_id: Number(groupId),
        period_id: Number(periods.id),
        participates,
        discipline_ids: participates
          ? [Number(firstDiscipline), Number(secondDiscipline)]
          : [],
        reason: reason.trim() || null,
      });
      setSelectionOpen(false);
      setSavedNotice("Выбор группы сохранён.");
      tests.reload();
    } catch (err) {
      setModalError(
        err instanceof Error ? err.message : "Не удалось сохранить выбор",
      );
    } finally {
      setModalBusy(false);
    }
  }

  function toggleTeacher(teacherId: number) {
    setSelectedTeachers((prev) =>
      prev.includes(teacherId)
        ? prev.filter((id) => id !== teacherId)
        : [...prev, teacherId],
    );
  }

  const dataError =
    tests.error ||
    eligible.error ||
    groups.error ||
    users.error ||
    disciplines.error ||
    departments.error ||
    periods.error;

  const pdfDisabled =
    !periods.id ||
    departments.loading ||
    !!departments.error ||
    !faculties.some((unit) => String(unit.id) === facultyId) ||
    action.busy;

  const windowStart = dateRow?.assignments?.[0]?.start_date || "";
  const windowEnd = dateRow?.assignments?.[0]?.end_date || "";

  return (
    <Page title={TITLES[mode]}>
      <Notice
        text={action.notice || savedNotice}
        error={action.failed && !!action.notice}
      />
      <Notice text={dataError} error />

      <div className={styles.toolbar}>
        <div className={styles.toolbarLeft}>
          <div className={styles.periodDropdown}>
            <Dropdown
              label="Семестр"
              value={periods.id}
              onChange={(value) => {
                periods.setId(value);
                setStatusFilter("ALL");
                closeModals();
              }}
              options={periods.data.map((row) => ({
                value: String(row.id),
                label: row.name,
              }))}
            />
          </div>

          {showStatusFilters && active.length > 0 && (
            <div className={styles.statusFilters} role="group" aria-label="Фильтр по статусу">
              {(
                [
                  ["ALL", "Все"],
                  ["PROPOSED", "Ожидают"],
                  ["AGREED", "Согласованы"],
                  ["REJECTED", "Отклонены"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  className={`${styles.statusChip} ${statusFilter === key ? styles.statusChipActive : ""}`}
                  aria-pressed={statusFilter === key}
                  onClick={() => setStatusFilter(key)}
                >
                  {label} ({counts[key]})
                </button>
              ))}
            </div>
          )}
        </div>

        <div className={styles.toolbarRight}>
          {["groups", "disciplines"].includes(mode) && (
            <Button
              title="Выбрать группу"
              color="btn-blue"
              disabled={!periods.id}
              onClick={() => openSelectionModal()}
            />
          )}

          {faculties.length > 0 && (
            <div className={styles.pdfControls}>
              {faculties.length > 1 && (
                <div className={styles.facultyDropdown}>
                  <Dropdown
                    label="Факультет / институт"
                    value={facultyId}
                    onChange={setFacultyId}
                    options={faculties.map((unit) => ({
                      value: String(unit.id),
                      label: unit.name,
                    }))}
                  />
                </div>
              )}
              <Button
                color="btn-blue"
                disabled={pdfDisabled}
                onClick={() =>
                  action.run(() =>
                    download(
                      `/exports/schedule/${periods.id}.pdf?department_id=${encodeURIComponent(facultyId)}`,
                      "schedule.pdf",
                    ),
                  )
                }
              >
                <span
                  className={styles.pdfButton}
                  title={
                    faculties.find((unit) => String(unit.id) === facultyId)
                      ?.name
                  }
                >
                  <Download size={16} />
                  <span>График PDF</span>
                </span>
              </Button>
            </div>
          )}
        </div>
      </div>

      {!departments.loading && !departments.error && faculties.length === 0 && (
        <p className="field-help">
          Нет доступных факультетов или институтов для формирования графика.
        </p>
      )}

      {visibleRows.length === 0 ? (
        <div className={styles.emptyState}>
          {active.length === 0
            ? "В выбранном семестре пока нет проверок."
            : "По выбранному фильтру проверок нет."}
        </div>
      ) : (
        <Table
          data={visibleRows}
          columns={[
            {
              header: "Группа",
              className: styles.groupCell,
              accessor: (row) => name(groups.data, row.group_id),
            },
            {
              header: "Дисциплина",
              accessor: (row) => name(disciplines.data, row.discipline_id),
            },
            {
              header: "Преподаватель",
              accessor: (row) =>
                row.assignments?.length
                  ? row.assignments
                      .map((item) => name(users.data, item.teacher_id))
                      .join(", ")
                  : name(users.data, row.teacher_id),
            },
            {
              header: "Дата и время (МСК)",
              accessor: (row) => {
                const start = row.assignments?.[0]?.start_date || null;
                const end = row.assignments?.[0]?.end_date || null;
                return (
                  <div className={styles.dateCell}>
                    <span>{formatMoscowDateTime(row.scheduled_at)}</span>
                    {start && end && (
                      <span className={styles.windowHint}>
                        Окно: {formatShortDate(start)} – {formatShortDate(end)}
                      </span>
                    )}
                  </div>
                );
              },
            },
            {
              header: "Аудитория",
              accessor: (row) => row.room || "—",
            },
            {
              header: "Согласование",
              accessor: (row) => agreementCapsule(row.agreement_status),
            },
            {
              header: "Комментарий",
              className: styles.commentCell,
              accessor: (row) => row.agreement_comment || "—",
            },
            {
              header: "Действие",
              className: styles.actionCell,
              accessor: (row) => {
                if (mode === "dates") {
                  const needsResponse = row.agreement_status === "PROPOSED";
                  return (
                    <button
                      type="button"
                      className={
                        needsResponse ? styles.rowBtnPrimary : styles.rowBtn
                      }
                      onClick={() => openDateModal(row)}
                    >
                      {needsResponse ? "Ответить" : "Изменить"}
                    </button>
                  );
                }
                if (mode === "teachers" || mode === "schedule") {
                  const unassigned = !row.assignments?.length;
                  return (
                    <button
                      type="button"
                      className={
                        unassigned ? styles.rowBtnPrimary : styles.rowBtn
                      }
                      onClick={() => openAssignModal(row)}
                    >
                      {unassigned ? "Назначить" : "Изменить"}
                    </button>
                  );
                }
                return (
                  <button
                    type="button"
                    className={styles.rowBtn}
                    onClick={() => openSelectionModal(String(row.group_id))}
                  >
                    Изменить
                  </button>
                );
              },
            },
          ]}
        />
      )}

      {mode === "schedule" && (
        <div className={styles.scheduleSection}>
          <ScheduleSubmission key={periods.id} periodId={periods.id} />
        </div>
      )}

      <Modal
        open={!!dateRow}
        onClose={closeModals}
        title="Согласование даты проверки"
        footer={
          <div className={styles.modalFooter}>
            <button
              type="button"
              className={styles.cancelBtn}
              disabled={modalBusy}
              onClick={closeModals}
            >
              Отмена
            </button>
            <button
              type="submit"
              form="date-agreement-form"
              className={`btn ${decision === "approve" ? "btn-blue" : "btn-red"}`}
              disabled={modalBusy}
            >
              {decision === "approve" ? "Согласовать" : "Отклонить"}
            </button>
          </div>
        }
      >
        {dateRow && (
          <form
            id="date-agreement-form"
            className={styles.modalForm}
            onSubmit={submitDateModal}
          >
            <div className={styles.summaryCard}>
              <div className={styles.summaryItem}>
                <span className={styles.summaryLabel}>Группа</span>
                <span className={styles.summaryValue}>
                  {name(groups.data, dateRow.group_id)}
                </span>
              </div>
              <div className={styles.summaryItem}>
                <span className={styles.summaryLabel}>Дисциплина</span>
                <span className={styles.summaryValue}>
                  {name(disciplines.data, dateRow.discipline_id)}
                </span>
              </div>
              <div className={styles.summaryItem}>
                <span className={styles.summaryLabel}>Аудитория</span>
                <span className={styles.summaryValue}>
                  {dateRow.room || "—"}
                </span>
              </div>
              <div className={styles.summaryItem}>
                <span className={styles.summaryLabel}>Текущее время</span>
                <span className={styles.summaryValue}>
                  {formatMoscowDateTime(dateRow.scheduled_at)}
                </span>
              </div>
              {windowStart && windowEnd && (
                <div className={styles.summaryItem}>
                  <span className={styles.summaryLabel}>Допустимое окно</span>
                  <span className={styles.summaryValue}>
                    {formatShortDate(windowStart)} – {formatShortDate(windowEnd)}
                  </span>
                </div>
              )}
            </div>

            <SegmentedToggle
              fullWidth
              value={decision}
              onChange={(value) => {
                setDecision(value as "approve" | "reject");
                setModalError("");
              }}
              options={[
                { value: "approve", label: "Согласовать" },
                { value: "reject", label: "Отклонить" },
              ]}
            />

            {decision === "approve" ? (
              <label className={styles.field}>
                Дата и время (Москва)
                <input
                  type="datetime-local"
                  required
                  value={dateValue}
                  min={windowStart ? `${windowStart}T00:00` : undefined}
                  max={windowEnd ? `${windowEnd}T23:59` : undefined}
                  onChange={(event) => setDateValue(event.target.value)}
                />
              </label>
            ) : (
              <label className={styles.field}>
                Причина отклонения
                <textarea
                  rows={3}
                  required
                  placeholder="Укажите причину отказа от предложенного времени…"
                  value={comment}
                  onChange={(event) => setComment(event.target.value)}
                />
              </label>
            )}

            {modalError && (
              <p className={styles.modalError} role="alert">
                {modalError}
              </p>
            )}
          </form>
        )}
      </Modal>

      <Modal
        open={!!assignRow}
        onClose={closeModals}
        title="Назначение преподавателей и периода"
        footer={
          <div className={styles.modalFooter}>
            <button
              type="button"
              className={styles.cancelBtn}
              disabled={modalBusy}
              onClick={closeModals}
            >
              Отмена
            </button>
            <button
              type="submit"
              form="assign-teachers-form"
              className="btn btn-blue"
              disabled={modalBusy}
            >
              Сохранить
            </button>
          </div>
        }
      >
        {assignRow && (
          <form
            id="assign-teachers-form"
            className={styles.modalForm}
            onSubmit={submitAssignModal}
          >
            <div className={styles.summaryCard}>
              <div className={styles.summaryItem}>
                <span className={styles.summaryLabel}>Группа</span>
                <span className={styles.summaryValue}>
                  {name(groups.data, assignRow.group_id)}
                </span>
              </div>
              <div className={styles.summaryItem}>
                <span className={styles.summaryLabel}>Дисциплина</span>
                <span className={styles.summaryValue}>
                  {name(disciplines.data, assignRow.discipline_id)}
                </span>
              </div>
            </div>

            <div className={styles.field}>
              <span>Преподаватели (выбрано: {selectedTeachers.length})</span>
              <div className={styles.teacherList}>
                {eligibleTeachers.loading ? (
                  <span className={styles.fieldHint}>Загрузка списка…</span>
                ) : eligibleTeachers.data.length === 0 ? (
                  <span className={styles.fieldHint}>
                    Нет доступных преподавателей.
                  </span>
                ) : (
                  eligibleTeachers.data.map((teacher) => (
                    <label key={teacher.id} className={styles.teacherItem}>
                      <input
                        type="checkbox"
                        checked={selectedTeachers.includes(teacher.id)}
                        onChange={() => toggleTeacher(teacher.id)}
                      />
                      <span>{teacher.full_name}</span>
                    </label>
                  ))
                )}
              </div>
            </div>

            <div className={styles.twoCol}>
              <label className={styles.field}>
                Начало периода
                <input
                  type="date"
                  required
                  value={periodStart}
                  onChange={(event) => setPeriodStart(event.target.value)}
                />
              </label>
              <label className={styles.field}>
                Конец периода
                <input
                  type="date"
                  required
                  min={periodStart || undefined}
                  value={periodEnd}
                  onChange={(event) => setPeriodEnd(event.target.value)}
                />
              </label>
            </div>

            <label className={styles.field}>
              Аудитория
              <input
                type="text"
                required
                placeholder="Например, 101"
                value={room}
                onChange={(event) => setRoom(event.target.value)}
              />
            </label>

            {modalError && (
              <p className={styles.modalError} role="alert">
                {modalError}
              </p>
            )}
          </form>
        )}
      </Modal>

      <Modal
        open={selectionOpen}
        onClose={closeModals}
        title="Участие группы и выбор дисциплин"
        footer={
          <div className={styles.modalFooter}>
            <button
              type="button"
              className={styles.cancelBtn}
              disabled={modalBusy}
              onClick={closeModals}
            >
              Отмена
            </button>
            <button
              type="submit"
              form="group-selection-form"
              className="btn btn-blue"
              disabled={modalBusy}
            >
              Сохранить выбор
            </button>
          </div>
        }
      >
        <form
          id="group-selection-form"
          className={styles.modalForm}
          onSubmit={submitSelectionModal}
        >
          <label className={styles.field}>
            Рекомендованная группа
            <select
              aria-label="Рекомендованная группа"
              required
              value={groupId}
              onChange={(event) => {
                const next = event.target.value;
                setGroupId(next);
                const existing = active.filter(
                  (row) => row.group_id === Number(next),
                );
                setFirstDiscipline(String(existing[0]?.discipline_id || ""));
                setSecondDiscipline(String(existing[1]?.discipline_id || ""));
              }}
            >
              <option value="">Выберите…</option>
              {eligible.data.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.name}
                </option>
              ))}
            </select>
          </label>

          <SegmentedToggle
            fullWidth
            value={participates ? "yes" : "no"}
            onChange={(value) => {
              setParticipates(value === "yes");
              setModalError("");
            }}
            options={[
              { value: "yes", label: "Участвует" },
              { value: "no", label: "Не участвует" },
            ]}
          />

          {participates && (
            <div className={styles.twoCol}>
              <label className={styles.field}>
                Первая дисциплина
                <select
                  aria-label="Первая дисциплина"
                  required
                  value={firstDiscipline}
                  onChange={(event) => setFirstDiscipline(event.target.value)}
                >
                  <option value="">Выберите…</option>
                  {disciplines.data.map((row) => (
                    <option key={row.id} value={row.id}>
                      {row.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className={styles.field}>
                Вторая дисциплина
                <select
                  aria-label="Вторая дисциплина"
                  required
                  value={secondDiscipline}
                  onChange={(event) => setSecondDiscipline(event.target.value)}
                >
                  <option value="">Выберите…</option>
                  {disciplines.data.map((row) => (
                    <option key={row.id} value={row.id}>
                      {row.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}

          <label className={styles.field}>
            {participates ? "Комментарий (необязательно)" : "Причина отказа"}
            <textarea
              rows={2}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          </label>

          {modalError && (
            <p className={styles.modalError} role="alert">
              {modalError}
            </p>
          )}
        </form>
      </Modal>
    </Page>
  );
}
