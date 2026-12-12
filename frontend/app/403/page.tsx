"use client";

import Link from "next/link";
import { logout } from "@/lib/session";

export default function Forbidden() {
  return (
    <main className="login-card">
      <h1>Доступ ограничен</h1>
      <Link href="/">На главную</Link>
      <button type="button" onClick={logout}>Сменить пользователя</button>
    </main>
  );
}
