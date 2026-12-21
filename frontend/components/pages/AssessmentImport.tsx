"use client";

import { useState } from "react";
import { Notice } from "@/components/Page";
import Button from "@/components/button/Button";
import Dropzone from "@/components/dropzone/Dropzone";
import { request } from "@/lib/api";
import styles from "./ReportsPage.module.css";

type Summary = {
  added: number;
  existing: number;
  unmatched_rows: number[];
  projects: number;
  other_grades: number;
  other_checks: number;
  duplicates: number;
};

export default function AssessmentImport({
  testingId,
  title,
}: {
  testingId: number;
  title: string;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function upload() {
    if (!file || busy) return;
    const form = new FormData();
    form.append("file", file);
    setBusy(true);
    setError("");
    try {
      const result = await request<Summary>(
        `/results/statement/${testingId}/import`,
        "POST",
        form,
      );
      setSummary(result);
      setFile(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить оценки");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className={styles.section} aria-label="Импорт оценок">
      <h3>{title}</h3>
      <div className={styles.assessmentImport}>
        <p>
          Загрузите оценки 3, 4 и 5 для этой группы и дисциплины.
          Курсовые проекты и уже заполненные ячейки будут пропущены.
        </p>
        <Dropzone
          title={file?.name ?? "Выбрать таблицу успеваемости"}
          hint="Перетащите файл или нажмите для выбора · XLSX до 5 МБ"
          accept=".xlsx"
          disabled={busy}
          onFile={(selected) => {
            setError("");
            setSummary(null);
            setFile(selected);
          }}
        />
        {file && (
          <Button
            title={busy ? "Загрузка…" : "Добавить оценки"}
            color="btn-blue"
            disabled={busy}
            onClick={upload}
          />
        )}
        <Notice text={error} error />
        {summary && (
          <div className={styles.summary} role="status">
            <strong>Добавлено оценок — {summary.added}</strong>
            {summary.projects > 0 && <p>Курсовые проекты — {summary.projects}</p>}
            {summary.other_grades > 0 && <p>Другие оценки и неявки — {summary.other_grades}</p>}
            {summary.other_checks > 0 && <p>Другие группы и дисциплины — {summary.other_checks}</p>}
            {summary.existing > 0 && <p>Уже заполнено — {summary.existing}</p>}
            {summary.duplicates > 0 && <p>Повторы в файле — {summary.duplicates}</p>}
            {summary.unmatched_rows.length > 0 && (
              <p>
                Не удалось однозначно определить студента. Проверьте ФИО в строках{" "}
                {summary.unmatched_rows.join(", ")}.
              </p>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
