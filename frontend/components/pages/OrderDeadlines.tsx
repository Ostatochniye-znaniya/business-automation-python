"use client";
import { CalendarDays, FileDown } from "lucide-react";
import Button from "@/components/button/Button";
import { API } from "@/lib/api";
import type { useOrderCalendar } from "@/lib/hooks";
import styles from "./DeadlineSettingsPage.module.css";

function day(value: string | null) {
  return value ? (
    <time dateTime={value}>{value.split("-").reverse().join(".")}</time>
  ) : (
    "Не указано"
  );
}

function range(start: string | null, end: string | null) {
  if (!start && !end) return "Не указано";
  if (!start) return <>до {day(end)}</>;
  if (!end) return <>с {day(start)}</>;
  return (
    <>
      {day(start)} — {day(end)}
    </>
  );
}

export function LoadError({ text, retry }: { text: string; retry: () => void }) {
  return (
    <div className="notice error row-actions" role="alert">
      {text}
      <Button title="Повторить" color="btn-blue" onClick={retry} />
    </div>
  );
}

export default function OrderDeadlines({
  calendar: { data, failed, retry },
  reportsOnly = false,
}: {
  calendar: ReturnType<typeof useOrderCalendar>;
  reportsOnly?: boolean;
}) {
  if (failed) return <LoadError text="Не удалось загрузить сроки." retry={retry} />;
  if (!data) return <p role="status">Загрузка сроков…</p>;
  if (!data.order_id)
    return (
      <p className="notice" role="status">
        {data.status}
      </p>
    );

  const reports = (
    <>
      <div>
        <dt>Электронный отчёт</dt>
        <dd>{day(data.electronic_report_deadline)}</dd>
      </div>
      {data.paper_reports_required && (
        <div>
          <dt>Бумажный отчёт</dt>
          <dd>{day(data.paper_report_deadline)}</dd>
        </div>
      )}
    </>
  );

  if (reportsOnly)
    return (
      <section className={styles.summary} aria-label="Сроки сдачи отчётов">
        <strong>
          <CalendarDays size={18} aria-hidden />
          Сроки сдачи
        </strong>
        <dl>{reports}</dl>
      </section>
    );

  return (
    <>
      <div className={styles.source}>
        <h2>Сроки по утверждённому приказу</h2>
        <a href={`${API}/orders/${data.order_id}/file`} download>
          <FileDown size={18} aria-hidden /> Скачать приказ (PDF)
        </a>
      </div>
      <div className={styles.deadlines}>
        <section>
          <h3>Этапы проверки</h3>
          <dl>
            <div>
              <dt>Подготовка</dt>
              <dd>{range(data.preparation_start_date, data.preparation_end_date)}</dd>
            </div>
            <div>
              <dt>Тестирование</dt>
              <dd>{range(data.testing_start_date, data.testing_end_date)}</dd>
            </div>
            <div>
              <dt>Завершение анализа</dt>
              <dd>{day(data.analysis_end_date)}</dd>
            </div>
          </dl>
        </section>
        <section>
          <h3>Сроки сдачи отчётов</h3>
          <dl>{reports}</dl>
        </section>
      </div>
    </>
  );
}
