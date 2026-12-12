"use client";

import { useEffect, useState } from "react";
import { request } from "@/lib/api";

type Slot = {
  id: number;
  groupName: string;
  disciplineName: string;
  scheduledDate: string;
  scheduledTime: string;
  room: string | null;
  lmsUrl: string | null;
};

export default function StudentSchedule() {
  const [slots, setSlots] = useState<Slot[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    request<Slot[]>("/students/schedule", "GET", undefined, controller.signal)
      .then(setSlots).catch(reason => {
        if (!controller.signal.aborted) setError(reason.message);
      });
    return () => controller.abort();
  }, []);
  return (
      <main className="main-container">
        <h1 className="text-bold">Расписание проверок</h1>
        {error && <p role="alert">{error}</p>}
        {!slots && !error && <p>Загрузка…</p>}
        {slots?.length === 0 && <p>Для вашей группы пока нет согласованных проверок.</p>}
        {slots && slots.length > 0 && <div className="table-wrapper">
          <table className="table-container">
            <thead><tr><th>Дата и время (Москва)</th><th>Группа</th><th>Дисциплина</th><th>Место</th></tr></thead>
            <tbody>{slots.map(slot => <tr key={slot.id}>
              <td>{slot.scheduledDate.split("-").reverse().join(".")}, {slot.scheduledTime}</td>
              <td>{slot.groupName}</td><td>{slot.disciplineName}</td>
              <td>{slot.room || (slot.lmsUrl && /^https?:\/\//i.test(slot.lmsUrl)
                ? <a href={slot.lmsUrl} target="_blank" rel="noopener noreferrer">Открыть LMS</a> : "—")}</td>
            </tr>)}</tbody>
          </table>
        </div>}
      </main>
  );
}
