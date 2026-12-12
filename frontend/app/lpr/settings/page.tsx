"use client";

import { useEffect, useState } from "react";
import Button from "@/components/button/Button";
import Modal from "@/components/modal/Modal";
import ClosureSummary from "@/components/statistics/ClosureSummary";
import { request } from "@/lib/api";

const titles = {
  semesters: "Семестры",
  faculties: "Факультеты",
  departments: "Кафедры",
  programs: "Учебные программы",
  disciplines: "Дисциплины",
};
type Section = keyof typeof titles;
type Entry = {
  id: number;
  name?: string;
  semesterYear?: number;
  semesterPart?: number;
  facultyName?: string;
  facultyId?: number;
  departmentId?: number;
  cypherOfTheDirection?: string;
};

function label(item: Entry) {
  if (item.semesterYear) return `${item.semesterYear}, ${item.semesterPart === 1 ? "весна" : "осень"}`;
  return item.facultyName || item.name || "Без названия";
}

export default function SettingsPage() {
  const [section, setSection] = useState<Section>("semesters");
  const [items, setItems] = useState<Entry[]>([]);
  const [parents, setParents] = useState<Entry[]>([]);
  const [editing, setEditing] = useState<Partial<Entry> | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const parent = section === "departments" ? "faculties"
    : section === "disciplines" || section === "programs" ? "departments" : null;
  const parentLabels = new Map(parents.map(item => [item.id, label(item)]));
  const parentField = parent === "faculties" ? "facultyId" : "departmentId";

  useEffect(() => {
    const controller = new AbortController();
    const load = (name: Section) => request<Entry[]>("/" + name, "GET", undefined, controller.signal);
    setError("");
    setItems([]);
    setBusy(true);
    Promise.all([load(section), parent ? load(parent) : []])
      .then(([records, related]) => {
        if (controller.signal.aborted) return;
        setItems(records);
        setParents(related);
      })
      .catch(reason => {
        if (!controller.signal.aborted) setError(reason.message);
      })
      .finally(() => { if (!controller.signal.aborted) setBusy(false); });
    return () => controller.abort();
  }, [section, parent, revision]);

  async function save(form?: HTMLFormElement) {
    if (!editing || busy) return;
    if (!form && (!editing.id || !confirm("Удалить запись?"))) return;
    const body: Record<string, string | number | null> = {};
    if (form) {
      for (const [key, value] of new FormData(form)) {
        const numeric = [parentField, "semesterYear", "semesterPart"].includes(key);
        body[key] = value ? (numeric ? Number(value) : String(value).trim()) : null;
      }
      if (section === "semesters") body.yearPart = 3 - Number(body.semesterPart);
    }
    setBusy(true);
    setError("");
    try {
      const path = "/" + section + (editing.id ? "/" + editing.id : "");
      await request(path, !form ? "DELETE" : editing.id ? "PUT" : "POST", form ? body : undefined);
      setEditing(null);
      setRevision(value => value + 1);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось изменить запись");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="main-container">
      <h1 className="text-bold">Семестры и справочники</h1>
      <div className="row-actions">
        <select className="input-field" aria-label="Раздел" value={section}
          onChange={event => setSection(event.target.value as Section)}>
          {Object.entries(titles).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
        </select>
        <Button color="btn-blue" title="Добавить запись" disabled={busy} onClick={() => setEditing({})} />
      </div>
      {!editing && error && <p role="alert">{error}</p>}
      {busy && !editing && <p role="status">Загрузка…</p>}
      <div className="table-wrapper">
        <table className="table-container">
          <thead><tr><th>Название</th>{parent && <th>Подразделение</th>}<th>Действия</th></tr></thead>
          <tbody>{items.map(item => (
            <tr key={item.id}>
              <td>{label(item)}</td>
              {parent && <td>{parentLabels.get(item[parentField] ?? 0) ?? "—"}</td>}
              <td>
                <Button color="btn-blue" title="Изменить" onClick={() => setEditing(item)} />
                {section === "semesters" && <ClosureSummary semester={String(item.id)} />}
              </td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <Modal open={!!editing} title={titles[section]} onClose={() => {
        if (!busy) { setEditing(null); setError(""); }
      }}>
        {editing && <form onSubmit={event => { event.preventDefault(); void save(event.currentTarget); }}>
          {section === "semesters" ? <>
            <label className="native-field">Год
              <input name="semesterYear" type="number" min={1900} max={9999} required defaultValue={editing.semesterYear} />
            </label>
            <label className="native-field">Семестр
              <select name="semesterPart" defaultValue={editing.semesterPart}>
                <option value="1">Весна</option><option value="2">Осень</option>
              </select>
            </label>
          </> : <>
            <label className="native-field">Название
              <input name={section === "faculties" ? "facultyName" : "name"} required maxLength={255}
                defaultValue={editing.facultyName ?? editing.name} />
            </label>
            {section === "programs" && <label className="native-field">Код направления
              <input name="cypherOfTheDirection" defaultValue={editing.cypherOfTheDirection ?? ""} />
            </label>}
            {parent && <label className="native-field">{parent === "faculties" ? "Факультет" : "Кафедра"}
              <select name={parentField} defaultValue={editing[parentField] ?? ""} required>
                <option value="">Выберите подразделение</option>
                {parents.map(option => <option key={option.id} value={option.id}>{label(option)}</option>)}
              </select>
            </label>}
          </>}
          {error && <p role="alert">{error}</p>}
          <div className="row-actions">
            <button type="submit" className="btn btn-blue" disabled={busy}>Сохранить</button>
            {editing.id && <Button color="btn-red" title="Удалить" disabled={busy} onClick={() => void save()} />}
          </div>
        </form>}
      </Modal>
    </main>
  );
}
