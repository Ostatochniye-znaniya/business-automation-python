"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, CheckCheck, Trash2 } from "lucide-react";
import { useUser } from "@/contexts/UserContext";
import { request } from "@/lib/api";
import type { NotificationsResponse, WorkflowNotification } from "@/lib/types";
import styles from "./NotificationBell.module.css";

function targetHref(role: string, type: string): string | null {
  if (role === "TEACHER") {
    return type.startsWith("report_") || type.startsWith("paper_report_")
      ? "/teacher/report"
      : "/teacher/dates";
  }
  if (role === "CHAIR_HEAD") return "/hod/teachers";
  if (role === "DEPARTMENT_RESPONSIBLE") return "/rod/schedule";
  return null;
}

function formatDate(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function NotificationBell() {
  const { userData } = useUser();
  const pathname = usePathname();
  const rootRef = useRef<HTMLDivElement>(null);
  const requestController = useRef<AbortController | null>(null);

  const [open, setOpen] = useState(false);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [items, setItems] = useState<WorkflowNotification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState<number | null>(null);
  const [markingAll, setMarkingAll] = useState(false);
  const [clearingAll, setClearingAll] = useState(false);

  const enabled = Boolean(userData && !["GUEST", "CHAIR_RESPONSIBLE"].includes(userData.role));
  const userId = userData?.id ?? null;

  const loadNotifications = useCallback(
    async (withLoader = false) => {
      if (!enabled || userId === null) return;
      requestController.current?.abort();
      const controller = new AbortController();
      requestController.current = controller;
      if (withLoader) setLoading(true);
      setError("");
      try {
        const data = await request<NotificationsResponse>(
          `/notifications?unread_only=${unreadOnly}&limit=50`,
          "GET",
          undefined,
          controller.signal,
        );
        if (!controller.signal.aborted) {
          setItems(data.items);
          setUnreadCount(data.unread_count);
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setError(
            err instanceof Error
              ? err.message
              : "Не удалось загрузить уведомления",
          );
        }
      } finally {
        if (!controller.signal.aborted && withLoader) setLoading(false);
      }
    },
    [enabled, userId, unreadOnly],
  );

  useEffect(() => {
    if (!enabled) return;
    loadNotifications(open);
    const timer = window.setInterval(() => {
      loadNotifications(false);
    }, 30000);
    const onFocus = () => {
      if (!document.hidden) loadNotifications(false);
    };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onFocus);
      requestController.current?.abort();
    };
  }, [enabled, pathname, open, loadNotifications]);

  useEffect(() => {
    if (!open) return;
    const onMouseDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onMouseDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onMouseDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  if (!enabled || !userData) return null;

  async function markRead(item: WorkflowNotification) {
    if (item.read_at) return;
    setBusyId(item.id);
    setError("");
    try {
      await request(`/notifications/${item.id}/read`, "PUT");
      const now = new Date().toISOString();
      setItems((prev) =>
        unreadOnly
          ? prev.filter((row) => row.id !== item.id)
          : prev.map((row) =>
              row.id === item.id ? { ...row, read_at: now } : row,
            ),
      );
      setUnreadCount((count) => Math.max(0, count - 1));
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Не удалось отметить уведомление прочитанным",
      );
    } finally {
      setBusyId(null);
    }
  }

  async function markAllRead() {
    if (unreadCount === 0) return;
    setMarkingAll(true);
    setError("");
    try {
      await request("/notifications/read-all", "PUT");
      const now = new Date().toISOString();
      setItems((prev) =>
        unreadOnly ? [] : prev.map((row) => ({ ...row, read_at: row.read_at ?? now })),
      );
      setUnreadCount(0);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Не удалось отметить все уведомления прочитанными",
      );
    } finally {
      setMarkingAll(false);
    }
  }

  async function deleteNotification(item: WorkflowNotification) {
    setBusyId(item.id);
    setError("");
    try {
      await request(`/notifications/${item.id}`, "DELETE");
      setItems((prev) => prev.filter((row) => row.id !== item.id));
      if (!item.read_at) {
        setUnreadCount((count) => Math.max(0, count - 1));
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Не удалось удалить уведомление",
      );
    } finally {
      setBusyId(null);
    }
  }

  async function clearAllNotifications() {
    if (items.length === 0 && unreadCount === 0) return;
    setClearingAll(true);
    setError("");
    try {
      await request("/notifications", "DELETE");
      setItems([]);
      setUnreadCount(0);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Не удалось очистить уведомления",
      );
    } finally {
      setClearingAll(false);
    }
  }

  return (
    <div className={styles.wrapper} ref={rootRef}>
      <button
        type="button"
        className={styles.trigger}
        aria-label="Уведомления"
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((value) => !value)}
      >
        <Bell size={18} />
        {unreadCount > 0 && (
          <span className={styles.badge} aria-label={`Непрочитанных: ${unreadCount}`}>
            {unreadCount > 99 ? "99+" : unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div
          className={styles.panel}
          role="dialog"
          aria-label="Уведомления"
        >
          <div className={styles.header}>
            <span className={styles.title}>Уведомления</span>
            <div className={styles.headerActions}>
              <button
                type="button"
                className={`${styles.filterBtn} ${unreadOnly ? styles.filterBtnActive : ""}`}
                aria-pressed={unreadOnly}
                onClick={() => setUnreadOnly((value) => !value)}
              >
                Непрочитанные
              </button>
              {unreadCount > 0 && (
                <button
                  type="button"
                  className={styles.markAllBtn}
                  disabled={markingAll || clearingAll}
                  onClick={markAllRead}
                  aria-label="Отметить все прочитанными"
                  title="Отметить все прочитанными"
                >
                  <CheckCheck size={15} />
                </button>
              )}
              {(items.length > 0 || unreadCount > 0) && (
                <button
                  type="button"
                  className={styles.clearAllBtn}
                  disabled={clearingAll || markingAll}
                  onClick={() => void clearAllNotifications()}
                  aria-label="Очистить все уведомления"
                  title="Очистить все уведомления"
                >
                  <Trash2 size={15} />
                </button>
              )}
            </div>
          </div>

          {error && (
            <p className={styles.error} role="alert">
              {error}
            </p>
          )}

          <div className={styles.list}>
            {loading && items.length === 0 ? (
              <p className={styles.empty}>Загрузка…</p>
            ) : items.length === 0 ? (
              <p className={styles.empty}>
                {unreadOnly ? "Нет непрочитанных уведомлений" : "Уведомлений пока нет"}
              </p>
            ) : (
              items.map((item) => {
                const isUnread = !item.read_at;
                const href = targetHref(userData.role, item.type);
                return (
                  <article
                    key={item.id}
                    className={`${styles.item} ${isUnread ? styles.unread : ""}`}
                  >
                    <div className={styles.itemHeader}>
                      <span className={styles.itemTitle}>
                        {isUnread && <span className={styles.dot} aria-hidden="true" />}
                        {item.title}
                      </span>
                      <time className={styles.time} dateTime={item.created_at}>
                        {formatDate(item.created_at)}
                      </time>
                    </div>
                    <p className={styles.message}>{item.message}</p>
                    <div className={styles.itemActions}>
                      {href && (
                        <Link
                          href={href}
                          className={styles.link}
                          onClick={() => {
                            if (isUnread) void markRead(item);
                            setOpen(false);
                          }}
                        >
                          Перейти
                        </Link>
                      )}
                      <div className={styles.itemRightActions}>
                        {isUnread && (
                          <button
                            type="button"
                            className={styles.readBtn}
                            disabled={busyId === item.id || clearingAll}
                            onClick={() => void markRead(item)}
                          >
                            Прочитано
                          </button>
                        )}
                        <button
                          type="button"
                          className={styles.deleteBtn}
                          disabled={busyId === item.id || clearingAll}
                          aria-label="Удалить уведомление"
                          title="Удалить"
                          onClick={() => void deleteNotification(item)}
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    </div>
                  </article>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
