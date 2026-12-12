"use client";

import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import AppShell from "@/components/AppShell";
import { ApiError, request } from "@/lib/api";
import { requireLogin } from "@/lib/session";
import type { User } from "@/lib/types";
import { UserContext } from "@/contexts/UserContext";

export function SessionGate({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const publicPage = path === "/login" || path === "/auth-redirect" || path === "/403";
  const [user, setUser] = useState<User | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (publicPage) {
      setUser(null);
      return;
    }
    const controller = new AbortController();
    setError("");
    request<User>("/users/me", "GET", undefined, controller.signal)
      .then(setUser)
      .catch((reason) => {
        if (controller.signal.aborted) return;
        if (reason instanceof ApiError && reason.status === 401) requireLogin();
        else if (reason instanceof ApiError && reason.status === 403) window.location.replace("/py/403");
        else setError("Не удалось получить профиль. Обновите страницу.");
      });
    return () => controller.abort();
  }, [publicPage]);

  if (publicPage) return children;
  if (error) return <p role="alert">{error}</p>;
  if (!user) return <p role="status">Загрузка профиля…</p>;
  return <UserContext.Provider value={user}><AppShell>{children}</AppShell></UserContext.Provider>;
}
