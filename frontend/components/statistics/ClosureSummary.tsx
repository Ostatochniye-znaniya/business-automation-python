"use client";

import { useState } from "react";
import { request } from "@/lib/api";
import { closureReasons, type PeriodClosureSummary as Summary } from "@/lib/types";



export default function ClosureSummary({ semester }: { semester: string }) {
  const [summary, setSummary] = useState<Summary>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function load(close = false) {
    setBusy(true);
    setError("");
    try {
      setSummary(await request<Summary>(
        `/semesters/${semester}/${close ? "close" : "closure-summary"}`,
        close ? "POST" : "GET",
      ));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить сводку");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Готовность к закрытию семестра">
      <button className="btn btn-blue" disabled={busy} onClick={() => void load()}>
        {busy ? "Загрузка…" : "Проверить готовность к закрытию семестра"}
      </button>
      {error && <p role="alert">{error}</p>}
      {summary && (
        <>
          {summary.closed ? <p>Семестр закрыт</p> : summary.total_checks > 0 && !summary.pending_checks.length && (
            <button type="button" className="btn btn-blue" disabled={busy}
              onClick={() => {
                if (window.confirm("Закрыть семестр? Изменить ведомости и решения после закрытия будет нельзя.")) void load(true);
              }}>Закрыть семестр</button>
          )}
          <dl>
            <dt>Проверок завершено</dt><dd>{summary.complete_checks} из {summary.total_checks}</dd>
            <dt>Ведомость не завершена</dt><dd>{summary.results_pending}</dd>
            <dt>Электронный отчёт не принят</dt><dd>{summary.electronic_pending}</dd>
            <dt>Обязательный бумажный отчёт не принят</dt><dd>{summary.paper_pending}</dd>
          </dl>
          {summary.pending_checks.length > 0 && (
            <details>
              <summary>Незавершённые проверки ({summary.pending_checks.length})</summary>
              <div className="table-wrapper">
                <table className="table-container">
                  <thead><tr><th>Группа</th><th>Дисциплина</th><th>Причины</th></tr></thead>
                  <tbody>
                    {summary.pending_checks.map((check) => (
                      <tr key={check.knowledge_test_id}>
                        <td>{check.group_name || "—"}</td>
                        <td>{check.discipline_name || "—"}</td>
                        <td>{check.reasons.map((reason) => closureReasons[reason]).join(", ")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}
        </>
      )}
    </section>
  );
}
