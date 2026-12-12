"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { request } from "@/lib/api";
import { finishLogin } from "@/lib/session";
import type { User } from "@/lib/types";

export default function AuthRedirect() {
  const started = useRef(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const access = new URLSearchParams(location.search).get("access");
    history.replaceState(null, "", location.pathname);
    if (!access) {
      setError("Сервис входа не передал токен.");
      return;
    }
    request<{ user: User }>("/auth/callback", "POST", { access })
      .then(({ user }) => finishLogin(user))
      .catch((reason) => setError(reason instanceof Error ? reason.message : "Ошибка входа"));
  }, []);
  return (
    <main className="login-card">
      {error ? <><p role="alert">{error}</p><Link href="/login">Вернуться ко входу</Link></>
        : <p role="status">Завершаем вход…</p>}
    </main>
  );
}
