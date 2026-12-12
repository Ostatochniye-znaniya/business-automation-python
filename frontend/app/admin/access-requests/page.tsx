"use client";

import { useEffect, useState } from "react";
import { adminRequest } from "@/services/adminRequest";

type AccessRequest = {
  id: number;
  name: string | null;
  email: string | null;
  requestedRole: string;
};

export default function AccessRequestsPage() {
  const [items, setItems] = useState<AccessRequest[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reason, setReason] = useState("");
  const [selected, setSelected] = useState<AccessRequest>();
  const pageSize = 25;

  useEffect(() => {
    const controller = new AbortController();
    adminRequest<{ items: AccessRequest[]; total: number }>(
      `/access-requests?page=${page}&pageSize=${pageSize}`,
      { signal: controller.signal },
    ).then(result => {
      setItems(result.items);
      setTotal(result.total);
      if (!result.items.length && page > 1) setPage(page - 1);
    }).catch(error => {
      if (!controller.signal.aborted) setError(error.message);
    });
    return () => controller.abort();
  }, [page, revision]);

  async function decide(approved: boolean) {
    if (!selected || busy) return;
    if (!approved && !reason.trim()) {
      setError("Укажите причину отказа");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await adminRequest(`/access-requests/${selected.id}/decision`, {
        method: "POST",
        body: JSON.stringify({ approved, reason: reason.trim() || null }),
      });
      setSelected(undefined);
      setReason("");
      setRevision(value => value + 1);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Не удалось обработать заявку");
    } finally {
      setBusy(false);
    }
  }

  return <main className="main-container">
    <h1 className="text-bold">Заявки на доступ</h1>
    {error && <p role="alert">{error}</p>}
    <div className="table-wrapper">
      <table className="table-container">
        <thead><tr><th>Пользователь</th><th>Запрошенная роль</th><th>Действие</th></tr></thead>
        <tbody>
          {items.map(item => <tr key={item.id}>
            <td>{item.name || "—"}<br />{item.email}</td>
            <td>{item.requestedRole}</td>
            <td><button className="btn btn-blue" disabled={busy} onClick={() => {
              setSelected(item);
              setReason("");
              setError("");
            }}>Рассмотреть</button></td>
          </tr>)}
          {!items.length && <tr><td colSpan={3}>Открытых заявок нет.</td></tr>}
        </tbody>
      </table>
    </div>
    {total > pageSize && <nav aria-label="Страницы заявок">
      <button className="btn" disabled={page === 1} onClick={() => setPage(page - 1)}>Назад</button>
      <button className="btn" disabled={page * pageSize >= total} onClick={() => setPage(page + 1)}>Вперёд</button>
    </nav>}
    {selected && <section className="p-block-with-padding">
      <h2>{selected.name || selected.email} · {selected.requestedRole}</h2>
      <label>Причина решения
        <textarea className="input-field" value={reason} maxLength={1000}
          onChange={event => setReason(event.target.value)} />
      </label>
      <button className="btn btn-blue" disabled={busy} onClick={() => void decide(true)}>Выдать роль</button>
      <button className="btn btn-red" disabled={busy} onClick={() => void decide(false)}>Отклонить</button>
      <button className="btn" disabled={busy} onClick={() => setSelected(undefined)}>Отмена</button>
    </section>}
  </main>;
}
