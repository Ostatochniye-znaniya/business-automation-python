"use client";
import { useCallback, useEffect, useState } from "react";
import { getAll, request } from "./api";
import { OrderCalendar, Period } from "./types";

export function useList<T>(path: string | null) {
  const [data, setData] = useState<T[]>([]),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(!!path),
    [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((value) => value + 1), []);
  useEffect(() => {
    const controller = new AbortController();
    if (!path) {
      setData([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    getAll<T>(path, controller.signal)
      .then((rows) => {
        setData(rows);
        setLoading(false);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) {
          setData([]);
          setError(reason.message);
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [path, version]);
  return { data, setData, error, loading, reload };
}
export function usePeriod({ syncUrl = false } = {}) {
  const list = useList<Period>("/periods");
  const [id, setId] = useState("");
  useEffect(() => {
    if (!list.data.length || list.data.some((row) => String(row.id) === id))
      return;
    const saved = syncUrl
      ? new URLSearchParams(window.location.search).get("period_id")
      : null;
    const initial =
      list.data.find((row) => String(row.id) === saved) ??
      list.data.find((row) => row.status === "OPEN") ??
      list.data[0];
    setId(String(initial.id));
  }, [list.data, id, syncUrl]);
  function selectPeriod(value: string) {
    const url = new URL(window.location.href);
    url.searchParams.set("period_id", value);
    window.history.replaceState(null, "", url);
    setId(value);
  }
  return {
    ...list,
    id,
    setId: syncUrl ? selectPeriod : setId,
    selected: list.data.find((row) => String(row.id) === id),
  };
}
export function useOrderCalendar(periodId: string) {
  const [data, setData] = useState<OrderCalendar | null>(null);
  const [failedId, setFailedId] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    setData(null);
    setFailedId("");
    if (!periodId) return;
    const controller = new AbortController();
    const { signal } = controller;
    request<OrderCalendar>(
      `/orders/calendar?period_id=${periodId}`,
      "GET",
      undefined,
      signal,
    )
      .then((result) => {
        if (!signal.aborted) setData(result);
      })
      .catch(() => {
        if (!signal.aborted) setFailedId(periodId);
      });
    return () => controller.abort();
  }, [periodId, attempt]);
  return {
    data: data?.period_id === Number(periodId) ? data : null,
    failed: !!periodId && failedId === periodId,
    retry: () => setAttempt((value) => value + 1),
  };
}
export function useAction(autoDismissMs = 0) {
  const [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false),
    [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!notice || failed || autoDismissMs <= 0) return;
    const timer = window.setTimeout(() => setNotice(""), autoDismissMs);
    return () => window.clearTimeout(timer);
  }, [notice, failed, autoDismissMs]);
  async function run(
    work: () => Promise<unknown>,
    successMessage = "Готово.",
  ) {
    setBusy(true);
    setNotice("");
    setFailed(false);
    try {
      await work();
      setNotice(successMessage);
    } catch (error) {
      setFailed(true);
      setNotice(
        error instanceof Error
          ? error.message
          : "Не удалось выполнить действие",
      );
    } finally {
      setBusy(false);
    }
  }
  return { notice, busy, failed, run };
}
