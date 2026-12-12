"use client";
import { useEffect, useState } from "react";
import Button from "@/components/button/Button";
import { Notice } from "@/components/Page";
import { ApiError, request } from "@/lib/api";
import { useAction } from "@/lib/hooks";
type Row = {
  student_id: number;
  full_name: string;
  intermediate_result: string;
  testing_result: string;
  participation_status: string;
};
export default function ResultsEditor({
  testId,
  onSaved,
  onCompleted,
}: {
  testId: number;
  onSaved: () => void;
  onCompleted: () => void;
}) {
  const [rows, setRows] = useState<Row[]>([]),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [rowErrors, setRowErrors] = useState<Record<number, string[]>>({});
  const [rosterVersion, setRosterVersion] = useState("");
  const [editable, setEditable] = useState(true);
  const statementPath = `/results/${testId}/statement`;
  const action = useAction();
  useEffect(() => {
    const controller = new AbortController();
    request<{ rows: Row[]; editable: boolean; roster_version: string }>(
      statementPath, "GET", undefined, controller.signal,
    ).then((value) => {
      if (controller.signal.aborted) return;
      setRows(value.rows);
      setEditable(value.editable);
      setRosterVersion(value.roster_version);
      setLoading(false);
    }).catch((reason: unknown) => {
      if (controller.signal.aborted) return;
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить ведомость");
      setLoading(false);
    });
    return () => controller.abort();
  }, [statementPath]);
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
      await request(statementPath, "PUT", {
        complete,
        roster_version: rosterVersion,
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
                        disabled={!editable}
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
                        disabled={!editable}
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
                        disabled={!editable || row.participation_status !== "PASSED"}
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
          {!editable && <p>Ведомость доступна только для просмотра.</p>}
          <div className="row-actions">
            <Button
              title="Сохранить результаты"
              color="btn-blue"
              disabled={!editable || action.busy || !rows.length}
              onClick={() => action.run(() => save())}
            />
            <Button
              title="Завершить ведомость"
              color="btn-green"
              disabled={!editable || action.busy || !rows.length}
              onClick={() => action.run(() => save(true))}
            />
          </div>
        </>
      )}
    </>
  );
}
