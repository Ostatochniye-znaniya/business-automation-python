"use client";
import type { AdminCheck } from "@/lib/types";

import { Eye } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import Page, { Notice } from "@/components/Page";
import Modal from "@/components/modal/Modal";
import Pagination from "@/components/pagination/Pagination";
import Table from "@/components/table/Table";
import { request } from "@/lib/api";
import { useList } from "@/lib/hooks";
import { Department, Period, periodStatuses, statuses } from "@/lib/types";
import styles from "./AdminChecksPage.module.css";

type ChecksPage = { items: AdminCheck[]; total: number };
type CheckResponse<T> = { path: string; data: T } | { path: string; error: string };

const pageSize = 10;
const searchDelayMs = 300;
const checkStatuses = ["PLANNED", "IN_PROGRESS", "COMPLETED", "CANCELLED"];
const agreementStatuses: Record<string, string> = {
  UNSCHEDULED: "Дата не назначена",
  PROPOSED: "Ожидает согласования",
  AGREED: "Дата согласована",
  REJECTED: "Дата отклонена",
};
const electronicStatuses: Record<string, string> = {
  MISSING: "Не сдан",
  SUBMITTED: "На рассмотрении",
  APPROVED: "Принят",
  REJECTED: "Возвращён",
};
const idFilters = ["period_id", "faculty_id", "department_id"];
const dateFilters = ["date_from", "date_to"];
const filterNames = [
  "search", ...idFilters, ...dateFilters, "status", "agreement_status", "electronic_status",
];

function readFilters(params: URLSearchParams) {
  const filters = new URLSearchParams();
  const search = params.get("search")?.trim().slice(0, 255);
  if (search) filters.set("search", search);
  for (const key of idFilters) {
    const value = params.get(key);
    if (value && /^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value))) {
      filters.set(key, value);
    }
  }
  for (const key of dateFilters) {
    const value = params.get(key);
    if (value && /^\d{4}-\d{2}-\d{2}$/.test(value)) filters.set(key, value);
  }
  for (const [key, values] of [
    ["status", checkStatuses],
    ["agreement_status", Object.keys(agreementStatuses)],
    ["electronic_status", Object.keys(electronicStatuses)],
  ] as const) {
    const value = params.get(key);
    if (value && values.includes(value)) filters.set(key, value);
  }
  return filters;
}
const dateFormat = new Intl.DateTimeFormat("ru-RU", {
  dateStyle: "short",
  timeStyle: "short",
  timeZone: "Europe/Moscow",
});

function scheduledTime(value: string | null) {
  if (!value) return "Не назначены";
  // The checks API returns UTC timestamps without an offset.
  const utc = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value) ? value : value + "Z";
  return dateFormat.format(new Date(utc));
}

function useCheckRequest<T>(path: string) {
  const [response, setResponse] = useState<CheckResponse<T>>();
  useEffect(() => {
    const controller = new AbortController();
    request<T>(path, "GET", undefined, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setResponse({ path, data });
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) setResponse({ path, error: error.message });
      });
    return () => controller.abort();
  }, [path]);
  return response?.path === path ? response : undefined;
}

function CheckDetails({ id, onClose }: { id: number; onClose: () => void }) {
  const response = useCheckRequest<AdminCheck>(`/administration/checks/${id}`);
  const check = response && "data" in response ? response.data : undefined;
  const error = response && "error" in response ? response.error : "";
  return (
    <Modal open title={`Проверка №${id}`} onClose={onClose}>
      <Notice text={error} error />
      {!response && <Notice text="Загружаем карточку…" />}
      {check && (
        <>
          <p className={styles.stage}>{check.stage}</p>
          {check.period_status === "CLOSED" && (
            <Notice text="Семестр закрыт. Изменения по проверке недоступны." />
          )}
          <dl className={styles.details}>
            <dt>Группа</dt>
            <dd>{check.group_name}</dd>
            <dt>Дисциплина</dt>
            <dd>{check.discipline_name}</dd>
            <dt>Семестр</dt>
            <dd>{check.period_name} · {periodStatuses[check.period_status]}</dd>
            <dt>Статус проверки</dt>
            <dd>{statuses[check.status] ?? check.status}</dd>
            <dt>Преподаватель</dt>
            <dd>{check.teacher_name ?? "Не назначен"}</dd>
            <dt>Дата и время (Москва)</dt>
            <dd>
              {scheduledTime(check.scheduled_at)}
            </dd>
            <dt>Аудитория</dt>
            <dd>{check.room || "Не указана"}</dd>
            <dt>Согласование даты</dt>
            <dd>
              {check.scheduled_at
                ? agreementStatuses[check.agreement_status] ?? check.agreement_status
                : agreementStatuses.UNSCHEDULED}
              {check.agreement_comment && <p>{check.agreement_comment}</p>}
            </dd>
            <dt>Электронный отчёт</dt>
            <dd>
              {electronicStatuses[check.electronic_status]
                ?? statuses[check.electronic_status]
                ?? check.electronic_status}
              {check.electronic_comment && <p>{check.electronic_comment}</p>}
            </dd>
            <dt>Бумажный отчёт</dt>
            <dd>
              {statuses[check.paper_status] ?? check.paper_status}
              {check.paper_status !== "NOT_REQUIRED" && check.paper_comment && <p>{check.paper_comment}</p>}
            </dd>
          </dl>
        </>
      )}
    </Modal>
  );
}

function ChecksContent() {
  const periods = useList<Period>("/periods");
  const units = useList<Department>("/departments");
  const searchParams = useSearchParams();
  const filters = readFilters(new URLSearchParams(searchParams.toString())).toString();
  const formRef = useRef<HTMLFormElement>(null);
  const [page, setPage] = useState(1);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const searchTimer = useRef<number | undefined>(undefined);
  const params = new URLSearchParams(filters);
  const faculty = params.get("faculty_id");
  const departments = units.data.filter((unit) =>
    unit.type === "DEPARTMENT" && (!faculty || String(unit.parent_id) === faculty)
  );
  params.set("offset", String((page - 1) * pageSize));
  params.set("limit", String(pageSize));
  const response = useCheckRequest<ChecksPage>(`/administration/checks?${params}`);
  const result = response && "data" in response ? response.data : undefined;
  const error = response && "error" in response ? response.error : "";

  useEffect(() => () => window.clearTimeout(searchTimer.current), []);

  useEffect(() => {
    window.clearTimeout(searchTimer.current);
    const saved = new URLSearchParams(filters);
    for (const key of filterNames) {
      const field = formRef.current?.elements.namedItem(key);
      if (field instanceof HTMLInputElement || field instanceof HTMLSelectElement) {
        field.value = saved.get(key) || "";
      }
    }
    setPage(1);
  }, [filters]);

  useEffect(() => {
    const saved = new URLSearchParams(filters);
    for (const key of idFilters) {
      const field = formRef.current?.elements.namedItem(key);
      if (field instanceof HTMLSelectElement) field.value = saved.get(key) || "";
    }
  }, [filters, periods.data, units.data]);

  function updateAddress(nextFilters: URLSearchParams) {
    const url = new URL(window.location.href);
    for (const key of filterNames) url.searchParams.delete(key);
    for (const [key, value] of nextFilters) url.searchParams.set(key, value);
    window.history.replaceState(null, "", url.pathname + url.search + url.hash);
    setPage(1);
  }

  function applyFilters(form: HTMLFormElement) {
    const nextFilters = new URLSearchParams();
    for (const [key, value] of new FormData(form)) {
      const filter = String(value).trim();
      if (filter) nextFilters.set(key, filter);
    }
    updateAddress(readFilters(nextFilters));
  }

  return (
    <Page title="Проверки">
      <form
        ref={formRef}
        className="form-grid"
        onChange={(event) => {
          window.clearTimeout(searchTimer.current);
          const form = event.currentTarget;
          if (event.target instanceof HTMLSelectElement && event.target.name === "faculty_id") {
            const chair = form.elements.namedItem("department_id");
            if (chair instanceof HTMLSelectElement) chair.value = "";
          }
          if (event.target instanceof HTMLInputElement && event.target.type === "search") {
            searchTimer.current = window.setTimeout(() => applyFilters(form), searchDelayMs);
          } else {
            applyFilters(form);
          }
        }}
        onSubmit={(event) => {
          event.preventDefault();
          window.clearTimeout(searchTimer.current);
          applyFilters(event.currentTarget);
        }}
        onReset={() => {
          window.clearTimeout(searchTimer.current);
          updateAddress(new URLSearchParams());
        }}
      >
        <label>
          Группа или дисциплина
          <input name="search" type="search" maxLength={255} placeholder="Например, 261-001" />
        </label>
        <label>
          Семестр
          <select name="period_id" disabled={periods.loading || !!periods.error}>
            <option value="">Все семестры</option>
            {params.get("period_id") && !periods.data.some((period) => String(period.id) === params.get("period_id")) && (
              <option value={params.get("period_id")!}>Семестр №{params.get("period_id")}</option>
            )}
            {periods.data.map((period) => (
              <option key={period.id} value={period.id}>{period.name}</option>
            ))}
          </select>
        </label>
        <label>
          Факультет / институт
          <select name="faculty_id" disabled={units.loading || !!units.error}>
            <option value="">Все факультеты</option>
            {units.data.filter((unit) => unit.type !== "DEPARTMENT").map((unit) => (
              <option key={unit.id} value={unit.id}>{unit.name}</option>
            ))}
          </select>
        </label>
        <label>
          Кафедра
          <select name="department_id" disabled={units.loading || !!units.error}>
            <option value="">Все кафедры</option>
            {departments.map((unit) => (
              <option key={unit.id} value={unit.id}>{unit.name}</option>
            ))}
          </select>
        </label>
        <label>
          Дата проверки с
          <input type="date" name="date_from" max={params.get("date_to") || undefined} />
        </label>
        <label>
          Дата проверки по
          <input type="date" name="date_to" min={params.get("date_from") || undefined} />
        </label>
        <label>
          Статус проверки
          <select name="status">
            <option value="">Все статусы</option>
            {checkStatuses.map((status) => (
              <option key={status} value={status}>{statuses[status]}</option>
            ))}
          </select>
        </label>
        <label>
          Согласование даты
          <select name="agreement_status">
            <option value="">Любое согласование</option>
            {Object.entries(agreementStatuses).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </label>
        <label>
          Электронный отчёт
          <select name="electronic_status">
            <option value="">Любое состояние</option>
            {Object.entries(electronicStatuses).map(([value, label]) => (
              <option key={value} value={value}>
                {value === "MISSING" ? "Не сдан (включая черновики)" : label}
              </option>
            ))}
          </select>
        </label>
        <button type="reset" className={`btn ${styles.reset}`}>Сбросить</button>
      </form>
      <Notice text={periods.error || units.error} error />
      <Notice text={error} error />
      {!response && <Notice text="Загружаем проверки…" />}
      {result && (
        <>
          <Notice text={result.total ? `Найдено проверок: ${result.total}` : "Проверки не найдены."} />
          {result.items.length > 0 && (
            <Table
              data={result.items}
              columns={[
                { header: "Группа", accessor: "group_name" },
                { header: "Дисциплина", accessor: "discipline_name" },
                { header: "Семестр", accessor: "period_name" },
                { header: "Дата и время (Москва)", accessor: (check) => scheduledTime(check.scheduled_at) },
                { header: "Статус", accessor: (check) => statuses[check.status] ?? check.status },
                { header: "Текущий этап", accessor: "stage" },
                {
                  header: "Карточка",
                  accessor: (check) => (
                    <button
                      type="button"
                      className={`btn btn-blue ${styles.viewButton}`}
                      aria-label={`Посмотреть проверку №${check.id}`}
                      aria-haspopup="dialog"
                      title={`Посмотреть проверку №${check.id}`}
                      onClick={() => setSelectedId(check.id)}
                    >
                      <Eye size={20} aria-hidden="true" />
                    </button>
                  ),
                },
              ]}
            />
          )}
          {result.total > pageSize && (
            <Pagination
              currentPage={page}
              totalPages={Math.ceil(result.total / pageSize)}
              onPageChange={setPage}
            />
          )}
        </>
      )}
      {selectedId !== null && (
        <CheckDetails key={selectedId} id={selectedId} onClose={() => setSelectedId(null)} />
      )}
    </Page>
  );
}

export default function AdminChecksPage() {
  return (
    <Suspense fallback={<Page title="Проверки"><Notice text="Загружаем фильтры…" /></Page>}>
      <ChecksContent />
    </Suspense>
  );
}
