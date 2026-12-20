"use client";
import type { FacultyStatistics, GroupStatistics, Summary } from "@/lib/types";
import { ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import Page, { Notice } from "@/components/Page";
import Dropdown from "@/components/dropdown/Dropdown";
import Table from "@/components/table/Table";
import { usePeriod } from "@/lib/hooks";
import { request } from "@/lib/api";
import styles from "./StatisticsPage.module.css";

function useStatistics<T>(path: string) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    request<T>(path, "GET", undefined, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setData(result);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(reason.message);
      });
    return () => controller.abort();
  }, [path]);
  return { data, error };
}

function GroupDetails({ group }: { group: GroupStatistics }) {
  return (
    <details className={styles.group}>
      <summary>
        <ChevronRight size={16} aria-hidden />
        <strong>{group.name}</strong>
        <span>Студентов в группе — {group.student_count}</span>
        <span>Проверок — {group.check_count}</span>
      </summary>
      {group.checks.length ? (
        <table
          className={styles.checks}
          aria-label={`Проверки группы ${group.name}`}
        >
          <thead>
            <tr>
              <th>Дисциплина</th>
              <th>Явки</th>
              <th>Неявки</th>
              <th>Недопуски</th>
            </tr>
          </thead>
          <tbody>
            {group.checks.map((check) => (
              <tr key={check.id}>
                <th scope="row">{check.discipline_name}</th>
                <td>{check.passed}</td>
                <td>{check.absent}</td>
                <td>{check.not_admitted}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row">Итого по проверкам</th>
              <td>{group.passed}</td>
              <td>{group.absent}</td>
              <td>{group.not_admitted}</td>
            </tr>
          </tfoot>
        </table>
      ) : (
        <Notice text="У группы нет проверок за этот семестр." />
      )}
    </details>
  );
}

function FacultyDetails({
  periodId,
  facultyId,
}: {
  periodId: string;
  facultyId: number;
}) {
  const { data, error } = useStatistics<FacultyStatistics>(
    `/dashboard/details?period_id=${periodId}&faculty_id=${facultyId}`,
  );
  if (error) return <Notice text={error} error />;
  if (!data) return <Notice text="Загрузка программ и групп…" />;
  if (!data.programs.length)
    return <Notice text="Нет программ с проверками за этот семестр." />;

  return data.programs.map((program) => (
    <details key={program.id} className={styles.program}>
      <summary>
        <ChevronRight size={18} aria-hidden />
        {program.code && `${program.code} · `}
        {program.name}
      </summary>
      {program.groups.length ? (
        program.groups.map((group) => (
          <GroupDetails key={group.id} group={group} />
        ))
      ) : (
        <Notice text="Нет групп за этот семестр." />
      )}
    </details>
  ));
}

export default function StatisticsPage() {
  const periods = usePeriod();
  return (
    <Page title="Статистика">
      <Notice text={periods.error} error />
      <div className="filter-grid">
        <Dropdown
          label="Семестр"
          value={periods.id}
          options={periods.data.map((row) => ({
            value: String(row.id),
            label: row.name,
          }))}
          onChange={periods.setId}
        />
      </div>
      {periods.loading && <Notice text="Загрузка семестров…" />}
      {!periods.loading && !periods.error && !periods.data.length && (
        <Notice text="Нет доступных семестров." />
      )}
      {periods.id && (
        <SemesterStatistics
          key={periods.id}
          periodId={periods.id}
          paperReports={periods.selected?.paper_reports_required}
        />
      )}
    </Page>
  );
}

function SemesterStatistics({
  periodId,
  paperReports,
}: {
  periodId: string;
  paperReports?: boolean;
}) {
  const [expanded, setExpanded] = useState<number | null>(null);
  const { data, error } = useStatistics<{ departments: Summary[] }>(
    `/dashboard?period_id=${periodId}`,
  );
  if (error) return <Notice text={error} error />;
  if (!data) return <Notice text="Загрузка статистики…" />;
  if (!data.departments.length)
    return <Notice text="Нет данных за этот семестр." />;

  return (
    <div className={styles.statistics}>
      <Table
        data={data.departments}
        renderDetails={(row) =>
          row.id === expanded && (
            <div className={styles.details}>
              <FacultyDetails periodId={periodId} facultyId={row.faculty_id} />
            </div>
          )
        }
        columns={[
          {
            header: "Подразделение",
            accessor: (row) => (
              <button
                type="button"
                className={styles.toggle}
                aria-expanded={expanded === row.id}
                onClick={() => setExpanded(expanded === row.id ? null : row.id)}
              >
                <ChevronRight size={18} aria-hidden />
                {row.name}
              </button>
            ),
          },
          {
            header: "Группы · норматив",
            accessor: (row) => row.groups.required,
          },
          { header: "Группы · факт", accessor: (row) => row.groups.actual },
          {
            header: "Дисциплины · норматив",
            accessor: (row) => row.disciplines.required,
          },
          {
            header: "Дисциплины · факт",
            accessor: (row) => row.disciplines.actual,
          },
          {
            header: "Электронные отчёты",
            accessor: (row) => row.reports.electronic_submitted,
          },
          {
            header: "Замечания",
            accessor: (row) => row.reports.electronic_with_issues,
          },
          ...(paperReports
            ? [
                {
                  header: "Бумажные отчёты",
                  accessor: (row: Summary) => row.reports.paper_submitted,
                },
              ]
            : []),
          {
            header: "Всё сдано",
            accessor: (row) => (row.all_submitted ? "Да" : "Нет"),
          },
        ]}
      />
    </div>
  );
}
