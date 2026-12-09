"use client";
import { useEffect, useState } from "react";
import Page, { Notice } from "@/components/Page";
import { useUser } from "@/contexts/UserContext";
import { useAction, usePeriod } from "@/lib/hooks";
import { download, request } from "@/lib/api";

type Schedule = { status: "SUBMITTED" | "APPROVED" | "REJECTED"; comment: string | null };
const labels = { SUBMITTED: "На рассмотрении", APPROVED: "Принят", REJECTED: "Возвращён" };

export default function SchedulePage() {
  const { userData } = useUser();
  const periods = usePeriod();
  const action = useAction();
  const [schedule, setSchedule] = useState<Schedule | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState("");
  const facultyId = userData?.department_id;
  const path = facultyId && periods.id ? `/report-workflow/schedules/${facultyId}/${periods.id}` : null;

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

  return <Page title="График ПОЗ">
    <Notice text={error || periods.error || action.notice} error={!!error || !!periods.error || action.failed} />
    <div className="form-grid">
      <label>Семестр<select value={periods.id} onChange={(event) => { periods.setId(event.target.value); setSchedule(null); setFile(null); }}>
        {periods.data.map((period) => <option key={period.id} value={period.id}>{period.name}</option>)}
      </select></label>
    </div>
    <p>{schedule ? `Статус: ${labels[schedule.status]}` : "График ещё не загружен."}</p>
    {schedule?.comment && <p>Замечание декана: {schedule.comment}</p>}
    {schedule && <button className="btn btn-blue" type="button" onClick={() => action.run(() => download(path! + "/file", "schedule.pdf"))}>Скачать текущий PDF</button>}
    {(!schedule || schedule.status === "REJECTED") && <form className="form-grid" onSubmit={(event) => {
      event.preventDefault();
      if (!path || !file) return;
      action.run(async () => {
        const body = new FormData();
        body.append("file", file);
        setSchedule(await request<Schedule>(path + "/file", "POST", body));
        setFile(null);
      });
    }}>
      <label>График в PDF<input type="file" accept=".pdf,application/pdf" required onChange={(event) => setFile(event.target.files?.[0] || null)} /></label>
      <button className="btn btn-blue" disabled={!path || !file || action.busy}>{schedule ? "Отправить исправленный PDF" : "Отправить декану"}</button>
    </form>}
  </Page>;
}
