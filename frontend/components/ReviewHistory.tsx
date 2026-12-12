"use client";

import { useState } from "react";
import { request } from "@/lib/api";

type Event = {
  id: number;
  action: "report.review.electronic" | "report.review.paper";
  actor_name: string;
  created_at: string;
  new_state: string;
  reason: string | null;
};

const stateLabels: Record<string, string> = {
  Signed: "Принят",
  Rejected: "Возвращён на доработку",
  Submitted: "Бумажный отчёт сдан",
  Pending: "Отметка о сдаче снята",
};

export default function ReviewHistory({ reportId }: { reportId: number }) {
  const [events, setEvents] = useState<Event[]>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [hasMore, setHasMore] = useState(false);

  async function load(before?: number) {
    setError("");
    setBusy(true);
    try {
      const suffix = before ? `&before=${before}` : "";
      const page = await request<Event[]>(`/reports/${reportId}/history?limit=20${suffix}`);
      setEvents((current) => before ? [...(current || []), ...page] : page);
      setHasMore(page.length === 20);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить историю");
    } finally {
      setBusy(false);
    }
  }

  return (
    <details onToggle={(event) => {
      if (event.currentTarget.open && !busy) void load();
    }}>
      <summary>История рассмотрения</summary>
      {error && <p role="alert">{error}</p>}
      {busy && <p role="status">Загрузка…</p>}
      {events?.length === 0 && <p>Пока нет записей о рассмотрении.</p>}
      {events && events.length > 0 && (
        <ol>
          {events.map((event) => (
            <li key={event.id}>
              <strong>{stateLabels[event.new_state] || event.new_state}</strong>
              <p>{event.actor_name} · <time dateTime={event.created_at}>
                {new Date(event.created_at).toLocaleString("ru-RU")}
              </time></p>
              {event.reason && <p>{event.reason}</p>}
            </li>
          ))}
        </ol>
      )}
      {hasMore && events && events.length > 0 && (
        <button className="btn btn-blue" disabled={busy}
          onClick={() => void load(events[events.length - 1].id)}>Показать ещё</button>
      )}
    </details>
  );
}
