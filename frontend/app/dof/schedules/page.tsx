"use client";
import { useEffect, useState } from "react";
import Page, { Notice } from "@/components/Page";
import { useUser } from "@/contexts/UserContext";
import { API, request } from "@/lib/api";
import { useAction, usePeriod } from "@/lib/hooks";

type Schedule = { status: "SUBMITTED" | "APPROVED" | "REJECTED"; comment: string | null; version: string };
const labels = { SUBMITTED: "На рассмотрении", APPROVED: "Принят", REJECTED: "Возвращён" };

export default function DeanSchedulesPage() {
  const { userData } = useUser();
  const periods = usePeriod();
  const action = useAction();
  const [schedule, setSchedule] = useState<Schedule | null>(null);
  const [approved, setApproved] = useState(true);
  const [comment, setComment] = useState("");
  const [error, setError] = useState("");
  const path = userData?.department_id && periods.id
    ? `/report-workflow/schedules/${userData.department_id}/${periods.id}` : null;

  useEffect(() => {
    if (!path) return;
    let active = true;
    request<Schedule>(path).then((value) => {
      if (active) { setSchedule(value); setError(""); }
    }).catch((reason) => {
      if (active) { setSchedule(null); setError(reason.message === "График ещё не загружен" ? "" : reason.message); }
    });
    return () => { active = false; };
  }, [path]);

  return <Page title="Графики ПОЗ">
    <Notice text={error || periods.error || action.notice} error={!!error || !!periods.error || action.failed} />
    <div className="form-grid">
      <label>Семестр<select value={periods.id} onChange={(event) => { periods.setId(event.target.value); setSchedule(null); }}>
        {periods.data.map((period) => <option key={period.id} value={period.id}>{period.name}</option>)}
      </select></label>
    </div>
    <p>{schedule ? `Статус: ${labels[schedule.status]}` : "График ещё не поступил."}</p>
    {schedule?.comment && <p>Замечание: {schedule.comment}</p>}
    {schedule && path && <a className="btn btn-blue" href={API + path + "/file?version=" + encodeURIComponent(schedule.version)} target="_blank" rel="noopener noreferrer">Открыть PDF</a>}
    {schedule?.status === "SUBMITTED" && path && <form className="form-grid" onSubmit={(event) => {
      event.preventDefault();
      action.run(async () => {
        const updated = await request<Schedule>(path + "/review", "PUT", { version: schedule.version, approved, comment: approved ? null : comment });
        setSchedule(updated);
      });
    }}>
      <label>Решение<select value={String(approved)} onChange={(event) => setApproved(event.target.value === "true")}>
        <option value="true">Принять</option><option value="false">Вернуть на исправление</option>
      </select></label>
      {!approved && <label>Замечание<input required maxLength={2000} value={comment} onChange={(event) => setComment(event.target.value)} /></label>}
      <button className="btn btn-blue" disabled={action.busy || (!approved && !comment.trim())}>Сохранить решение</button>
    </form>}
  </Page>;
}
