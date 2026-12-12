"use client";

import { useEffect, useState } from "react";
import Button from "@/components/button/Button";
import { Notice } from "@/components/Page";
import { SSO_CONFIGURED } from "@/config";
import { request } from "@/lib/api";
import { finishLogin, signIn } from "@/lib/session";
import type { User } from "@/lib/types";

type DemoRole = { role_slug: string; role: string };

export default function Login() {
  const [roles, setRoles] = useState<DemoRole[]>();
  const [selected, setSelected] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    request<{ available_roles: DemoRole[] }>("/auth/dev-users", "GET", undefined, controller.signal)
      .then(({ available_roles }) => {
        setRoles(available_roles);
        setSelected(available_roles[0]?.role_slug ?? "");
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("Не удалось загрузить варианты входа.");
      });
    return () => controller.abort();
  }, []);

  async function login() {
    setBusy(true);
    try {
      const result = await request<{ user: User }>(
        "/auth/dev-login?role=" + encodeURIComponent(selected), "POST",
      );
      finishLogin(result.user);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось войти");
      setBusy(false);
    }
  }

  return (
    <main className="login-card">
      <img className="theme-aware-logo" src="/py/mpu_logo_l.png" width="220" alt="Московский Политех" />
      <h1>Проверка остаточных знаний</h1>
      <Notice text={error} error />
      {SSO_CONFIGURED && <Button title="Войти через ЕУЗ Политеха" color="btn-blue" onClick={signIn} />}
      {roles && roles.length > 0 && (
        <>
          <label className="native-field">
            Роль на демостенде
            <select value={selected} onChange={(event) => setSelected(event.target.value)}>
              {roles.map(({ role_slug, role }) => (
                <option key={role_slug} value={role_slug}>{role}</option>
              ))}
            </select>
          </label>
          <Button title="Войти" color="btn-blue" disabled={busy || !selected} onClick={login} />
        </>
      )}
      {!SSO_CONFIGURED && roles?.length === 0 && <p role="status">Вход через ЕУЗ пока не настроен.</p>}
    </main>
  );
}
