"use client";

import { useEffect, useState } from "react";
import { Notice } from "@/components/Page";
import Modal from "@/components/modal/Modal";
import Table from "@/components/table/Table";
import { request } from "@/lib/api";
import { closureReasons, Period, PeriodClosureSummary } from "@/lib/types";
import styles from "./PeriodClosureDialog.module.css";

export default function PeriodClosureDialog({
  period,
  onClose,
  onClosed,
}: {
  period: Period;
  onClose: () => void;
  onClosed: () => void;
}) {
  const [summary, setSummary] = useState<PeriodClosureSummary>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setSummary(undefined);
    setError("");
    request<PeriodClosureSummary>(
      `/periods/${period.id}/closure-summary`, "GET", undefined, controller.signal,
    )
      .then((data) => {
        if (!controller.signal.aborted) setSummary(data);
      })
      .catch((reason: Error) => {
        if (!controller.signal.aborted) setError(reason.message);
      });
    return () => controller.abort();
  }, [period.id, attempt]);

  async function closePeriod() {
    setBusy(true);
    setError("");
    try {
      await request(`/periods/${period.id}/close`, "POST");
      onClosed();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось закрыть семестр");
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      title={`Закрытие семестра «${period.name}»`}
      onClose={() => { if (!busy) onClose(); }}
      footer={
        <>
          <button className={`btn ${styles.cancel}`} disabled={busy} onClick={onClose}>Отмена</button>
          <button
            className="btn btn-red"
            disabled={!summary || busy || summary.period_status === "CLOSED"}
            onClick={closePeriod}
          >
            {busy ? "Закрываем…" : "Подтвердить закрытие"}
          </button>
        </>
      }
    >
      <Notice text={error} error />
      {!summary && !error && <Notice text="Загружаем сводку…" />}
      {!summary && error && (
        <button className="btn btn-blue" onClick={() => setAttempt((value) => value + 1)}>
          Повторить загрузку
        </button>
      )}
      {summary && (
        <>
          <dl className={styles.summary}>
            <dt>Проверок без учёта отменённых</dt><dd>{summary.total_checks}</dd>
            <dt>Все этапы завершены</dt><dd>{summary.complete_checks}</dd>
            <dt>Ведомость не завершена</dt><dd>{summary.results_pending}</dd>
            <dt>Электронный отчёт не принят</dt><dd>{summary.electronic_pending}</dd>
            <dt>Обязательный бумажный отчёт не принят</dt><dd>{summary.paper_pending}</dd>
          </dl>
          {!summary.paper_reports_required && <p>Бумажные отчёты в этом семестре не требуются.</p>}
          {summary.pending_checks.length ? (
            <>
              <p>У одной проверки могут оставаться несколько незавершённых этапов.</p>
              <details className={styles.pending}>
                <summary>Показать незавершённые проверки ({summary.pending_checks.length})</summary>
                <Table
                  data={summary.pending_checks}
                  columns={[
                    { header: "Группа", accessor: "group_name" },
                    { header: "Дисциплина", accessor: "discipline_name" },
                    {
                      header: "Причины",
                      accessor: (row) => row.reasons.map((reason) => closureReasons[reason]).join("; "),
                    },
                  ]}
                />
              </details>
            </>
          ) : (
            <p>{summary.total_checks ? "Все проверки завершены." : "В семестре нет действующих проверок."}</p>
          )}
          <p>
            {summary.pending_checks.length > 0 && "Останутся незавершённые проверки. "}
            После закрытия редактирование данных семестра будет недоступно.
          </p>
        </>
      )}
    </Modal>
  );
}
