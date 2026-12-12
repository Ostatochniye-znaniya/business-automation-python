"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

type Group = { id: number; groupNumber: string; studyProgramId: number | null; educationLevel: string | null };
type Program = { id: number; name: string; cypherOfTheDirection?: string | null };
type GroupForm = { id?: number; groupNumber: string; studyProgramId: string; educationLevel: string };

export default function StudyGroups() {
  const [groups, setGroups] = useState<Group[]>([]);
  const [programs, setPrograms] = useState<Program[]>([]);
  const [editing, setEditing] = useState<GroupForm | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  async function load(signal?: AbortSignal) {
    const [nextGroups, nextPrograms] = await Promise.all([
      api.get<Group[]>("/groups", { signal }),
      api.get<Program[]>("/programs", { signal }),
    ]);
    if (!signal?.aborted) {
      setGroups(nextGroups);
      setPrograms(nextPrograms);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal).catch((reason: unknown) => {
      if (!controller.signal.aborted) {
        setError(reason instanceof Error ? reason.message : "Не удалось загрузить список");
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, []);

  async function change(work: () => Promise<unknown>) {
    setSaving(true);
    setError("");
    try {
      await work();
      setEditing(null);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить изменения");
    } finally {
      setSaving(false);
    }
  }

  return (
    <main className="main-container">
      <h1 className="text-bold">Учебные группы</h1>
      {error && <p role="alert">{error}</p>}
      <button className="btn btn-blue" disabled={saving || loading}
        onClick={() => setEditing({ groupNumber: "", studyProgramId: "", educationLevel: "" })}>
        Добавить группу
      </button>
      {editing && (
        <form className="p-block-with-padding" onSubmit={(event) => {
          event.preventDefault();
          const data = {
            groupNumber: editing.groupNumber.trim(),
            studyProgramId: Number(editing.studyProgramId),
            educationLevel: editing.educationLevel,
          };
          if (!data.groupNumber || !data.studyProgramId) return;
          void change(() => editing.id
            ? api.put("/groups/" + editing.id, data)
            : api.post("/groups", data));
        }}>
          <label>
            Номер группы
            <input className="input-field" required maxLength={50} value={editing.groupNumber}
              onChange={(event) => setEditing({ ...editing, groupNumber: event.target.value })} />
          </label>
          <label>
            Учебная программа
            <select required value={editing.studyProgramId}
              onChange={(event) => setEditing({ ...editing, studyProgramId: event.target.value })}>
              <option value="">Выберите программу</option>
              {programs.map((program) => <option key={program.id} value={program.id}>{program.name}</option>)}
            </select>
          </label>
          <label>
            Уровень образования
            <select required value={editing.educationLevel}
              onChange={(event) => setEditing({ ...editing, educationLevel: event.target.value })}>
              <option value="">Выберите уровень</option>
              <option value="bachelor">Бакалавриат</option>
              <option value="specialist">Специалитет</option>
              <option value="master">Магистратура</option>
            </select>
          </label>
          <button type="submit" className="btn btn-blue" disabled={saving}>Сохранить</button>
          <button type="button" className="btn" disabled={saving} onClick={() => setEditing(null)}>Отмена</button>
        </form>
      )}
      {loading ? <p>Загрузка…</p> : (
        <div className="table-wrapper">
          <table className="table-container">
            <thead>
              <tr><th>Группа</th><th>Программа</th><th>Шифр</th><th>Действия</th></tr>
            </thead>
            <tbody>
              {groups.map((group) => {
                const program = programs.find((item) => item.id === group.studyProgramId);
                return (
                  <tr key={group.id}>
                    <td>{group.groupNumber}</td>
                    <td>{program?.name || "—"}</td>
                    <td>{program?.cypherOfTheDirection || "—"}</td>
                    <td>
                      <button className="btn btn-blue" disabled={saving} onClick={() => setEditing({
                        id: group.id,
                        educationLevel: group.educationLevel ?? "",
                        groupNumber: group.groupNumber,
                        studyProgramId: group.studyProgramId?.toString() || "",
                      })}>Изменить</button>
                      <button className="btn btn-red" disabled={saving} onClick={() => {
                        if (window.confirm("Удалить группу " + group.groupNumber + "?")) {
                          void change(() => api.delete("/groups/" + group.id));
                        }
                      }}>Удалить</button>
                    </td>
                  </tr>
                );
              })}
              {groups.length === 0 && <tr><td colSpan={4}>Групп пока нет</td></tr>}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
