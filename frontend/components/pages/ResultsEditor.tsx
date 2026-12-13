"use client";
import { useEffect, useState } from "react";
import Button from "@/components/button/Button";
import { Notice } from "@/components/Page";
import { ApiError, getAll, request } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import type { AssessmentType } from "@/lib/types";
type Row = {
  student_id: number;
  full_name: string;
  intermediate_result: string;
  testing_result: string;
  participation_status: string;
};
export default function ResultsEditor({
  testId,
  initialAssessment,
  onSaved,
  onCompleted,
}: {
  testId: number;
  initialAssessment?: AssessmentType | null;
  onSaved: () => void;
  onCompleted: () => void;
}) {
  const [version, setVersion] = useState<string>();
  const [assessment, setAssessment] = useState<AssessmentType | "">(initialAssessment ?? "");
  const [assessmentChanged, setAssessmentChanged] = useState(false);
  const [rows, setRows] = useState<Row[]>([]),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [rowErrors, setRowErrors] = useState<Record<number, string[]>>({});
  const action = useAction();
  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      request<{ id: number; full_name: string; version?: string }[]>(
        `/workflow/testing/${testId}/roster`,
        "GET",
        undefined,
        controller.signal,
      ),
      getAll<{
        student_id: number;
        intermediate_result: number | null;
        testing_result: number | null;
        participation_status: string;
      }>(`/results?knowledge_test_id=${testId}`, controller.signal),
    ])
      .then(([students, results]) => {
        setVersion(students[0]?.version);
        setRows(
          students.map((student) => {
            const result = results.find((row) => row.student_id === student.id);
            return {
              student_id: student.id,
              full_name: student.full_name,
              intermediate_result: String(result?.intermediate_result ?? ""),
              testing_result: String(result?.testing_result ?? ""),
              participation_status: result?.participation_status || "PASSED",
            };
          }),
        );
        setLoading(false);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) {
          setError(reason.message);
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [testId]);
  function change(index: number, key: keyof Row, value: string) {
    setRowErrors((current) => {
      const updated = { ...current };
      delete updated[rows[index].student_id];
      return updated;
    });
    setRows((current) =>
      current.map((row, i) =>
        i === index
          ? {
              ...row,
              [key]: value,
              ...(key === "participation_status" && value !== "PASSED"
                ? { testing_result: "" }
                : {}),
            }
          : row,
      ),
    );
  }
  async function save(complete = false) {
    setRowErrors({});
    try {
      await request(`/results/statement/${testId}`, "PUT", {
        complete,
        roster_version: version,
        ...(assessmentChanged ? { assessment_type: assessment || null } : {}),
        rows: rows.map((row) => ({
          student_id: row.student_id,
          participation_status: row.participation_status,
          intermediate_result: row.intermediate_result === "" ? null : Number(row.intermediate_result),
          testing_result: row.testing_result === "" ? null : Number(row.testing_result),
        })),
      });
    } catch (reason) {
      if (reason instanceof ApiError && Array.isArray(reason.detail)) {
        const errors: Record<number, string[]> = {};
        for (const { student_id, row_index, message } of reason.detail) {
          const id = student_id ?? rows[row_index]?.student_id;
          if (typeof id === "number" && typeof message === "string") {
            (errors[id] ??= []).push(message);
          }
        }
        setRowErrors(errors);
      }
      throw reason;
    }
    onSaved();
    if (complete) onCompleted();
  }
  return (
    <>
      <Notice text={error || action.notice} error={!!error || action.failed} />
      {loading ? (
        <p>Загрузка ведомости…</p>
      ) : (
        <>
          <label>
            Форма контроля
            <select
              aria-label="Форма контроля"
              value={assessment}
              onChange={(event) => {
                setAssessment(event.target.value as AssessmentType | "");
                setAssessmentChanged(true);
                setRowErrors({});
              }}
            >
              <option value="">Не указана</option>
              <option value="EXAM">Экзамен</option>
              <option value="CREDIT">Зачёт</option>
              <option value="GRADED_CREDIT">Дифференцированный зачёт</option>
            </select>
          </label>
          {assessment === "CREDIT" && <p>1 — зачтено, 0 — не зачтено.</p>}
          <div className="table-wrapper">
            <table className="table-container">
              <thead>
                <tr>
                  <th>Студент</th>
                  <th>Промежуточная аттестация</th>
                  <th>Участие</th>
                  <th>Результат тестирования</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr key={row.student_id} style={rowErrors[row.student_id] ? { backgroundColor: "#fff0f0" } : undefined}>
                    <td>
                      {row.full_name}
                      {rowErrors[row.student_id] && (
                        <p role="alert" style={{ color: "#b42318" }}>
                          {rowErrors[row.student_id].join("; ")}
                        </p>
                      )}
                    </td>
                    <td>
                      <input
                        aria-label={`Промежуточная аттестация ${row.full_name}`}
                        type="number"
                        step="any"
                        value={row.intermediate_result}
                        onChange={(event) =>
                          change(
                            index,
                            "intermediate_result",
                            event.target.value,
                          )
                        }
                      />
                    </td>
                    <td>
                      <select
                        aria-label={`Участие ${row.full_name}`}
                        value={row.participation_status}
                        onChange={(event) =>
                          change(
                            index,
                            "participation_status",
                            event.target.value,
                          )
                        }
                      >
                        <option value="PASSED">Прошёл тестирование</option>
                        <option value="ABSENT">Не явился</option>
                        <option value="NOT_ADMITTED">Не допущен</option>
                      </select>
                    </td>
                    <td>
                      <input
                        aria-label={`Результат ${row.full_name}`}
                        type="number"
                        step="any"
                        disabled={row.participation_status !== "PASSED"}
                        value={row.testing_result}
                        onChange={(event) =>
                          change(index, "testing_result", event.target.value)
                        }
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="row-actions">
            <Button
              title="Сохранить результаты"
              color="btn-blue"
              disabled={action.busy || !rows.length}
              onClick={() => action.run(() => save())}
            />
            <Button
              title="Завершить ведомость"
              color="btn-green"
              disabled={action.busy || !rows.length}
              onClick={() => action.run(() => save(true))}
            />
          </div>
        </>
      )}
    </>
  );
}
