"use client";

import { useEffect, useState } from "react";
import { adminRequest } from "@/services/adminRequest";

type Item = { id: number; name: string };
type Directory = {
  programs: Item[];
  disciplines: Item[];
  teachers: Item[];
  curriculum: { programId: number; disciplineId: number }[];
  groups: Item[];
  students: (Item & { eligible: boolean })[];
  members: { groupId: number; userId: number }[];
  assignments: { disciplineId: number; teacherId: number }[];
};

async function loadDirectory(signal?: AbortSignal): Promise<Directory> {
  const [teaching, rosters] = await Promise.all([
    adminRequest<Omit<Directory, "groups" | "students" | "members">>("/teaching-directory", { signal }),
    adminRequest<Pick<Directory, "groups" | "students" | "members">>("/teaching-directory/groups", { signal }),
  ]);
  return { ...teaching, ...rosters };
}

export default function TeachingDirectoryPage() {
  const [directory, setDirectory] = useState<Directory>();
  const [section, setSection] = useState<"programs" | "disciplines" | "groups">("programs");
  const [entryId, setEntryId] = useState(0);
  const [selected, setSelected] = useState<number[]>([]);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    loadDirectory(controller.signal).then(setDirectory)
      .catch(error => {
        if (!controller.signal.aborted) setError(error.message);
      });
    return () => controller.abort();
  }, []);

  function selectEntry(id: number) {
    setEntryId(id);
    setError("");
    setMessage("");
    setSelected(section === "programs"
      ? directory?.curriculum.filter(row => row.programId === id).map(row => row.disciplineId) ?? []
      : section === "disciplines"
        ? directory?.assignments.filter(row => row.disciplineId === id).map(row => row.teacherId) ?? []
        : directory?.members.filter(row => row.groupId === id).map(row => row.userId) ?? []);
  }

  async function save() {
    setSaving(true);
    setError("");
    setMessage("");
    try {
      await adminRequest(`/teaching-directory/${section}/${entryId}`, {
        method: "PUT", body: JSON.stringify({ ids: selected }),
      });
      setDirectory(await loadDirectory());
      setMessage("Изменения сохранены");
    } catch (error) {
      setError(error instanceof Error ? error.message : "Не удалось сохранить изменения");
    } finally {
      setSaving(false);
    }
  }

  const entries = directory?.[section] ?? [];
  const choices = (section === "programs" ? directory?.disciplines : section === "disciplines" ? directory?.teachers : directory?.students.filter(item => item.eligible || selected.includes(item.id))) ?? [];
  const hiddenCount = selected.filter(id => !choices.some(item => item.id === id)).length;

  return (
    <main className="main-container">
      <h1 className="text-bold">Учебные связи</h1>
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      {directory && <fieldset disabled={saving} className="p-block-with-padding">
        <label htmlFor="directory-section">Раздел</label>
        <select id="directory-section" value={section} onChange={event => {
            const value = event.target.value;
            if (value === "programs" || value === "disciplines" || value === "groups") setSection(value);
            selectEntry(0);
          }}>
            <option value="programs">Дисциплины учебной программы</option>
            <option value="disciplines">Преподаватели дисциплины</option>
            <option value="groups">Состав учебной группы</option>
        </select>
        <label htmlFor="directory-entry">
          {section === "programs" ? "Программа" : section === "disciplines" ? "Дисциплина" : "Группа"}
        </label>
        <select id="directory-entry" value={entryId} onChange={event => selectEntry(Number(event.target.value))}>
            <option value={0}>Выберите запись</option>
            {entries.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
        {entryId > 0 && <>
          <ul>{choices.map(item => <li key={item.id}>
            <label>
              <input type="checkbox" checked={selected.includes(item.id)} onChange={event => {
                const checked = event.target.checked;
                setSelected(values => checked ? [...values, item.id] : values.filter(id => id !== item.id));
              }} /> {item.name}
            </label>
          </li>)}</ul>
          {!choices.length && <p>Доступных записей пока нет.</p>}
          {hiddenCount > 0 && <button className="btn" onClick={() =>
            setSelected(values => values.filter(id => choices.some(item => item.id === id)))
          }>Убрать недействующие назначения ({hiddenCount})</button>}
          <button className="btn btn-blue" disabled={hiddenCount > 0} onClick={() => void save()}>Сохранить</button>
        </>}
      </fieldset>}
    </main>
  );
}
