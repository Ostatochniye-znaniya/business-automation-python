"use client";

import { useCallback, useEffect, useState } from "react";
import { request } from "@/lib/api";

type Notice = { id: number; title: string; message: string; readAt: string | null };

export default function Notifications({ department = false }: { department?: boolean }) {
  const [items, setItems] = useState<Notice[]>([]);
  const [error, setError] = useState("");
  const endpoint = department ? "/testing/department-notifications" : "/teacher/notifications";
  const refresh = useCallback(async () => {
    try {
      setItems(await request<Notice[]>(endpoint));
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось получить уведомления");
    }
  }, [endpoint]);

  useEffect(() => {
    void refresh();
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [refresh]);

  async function mark(id: number) {
    try {
      await request(`${endpoint}/${id}/read`, "PUT");
      await refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось отметить уведомление");
    }
  }

  return <details className="p-block-with-padding">
    <summary>Уведомления · непрочитанных {items.filter(n => !n.readAt).length}</summary>
    {error && <p role="alert">{error}</p>}
    {items.length === 0 && !error && <p>Уведомлений пока нет.</p>}
    {items.map(item => <article key={item.id}>
      <strong>{item.title}</strong>
      <p>{item.message}</p>
      {!item.readAt && <button className="btn btn-blue" onClick={() => void mark(item.id)}>Прочитано</button>}
    </article>)}
  </details>;
}
