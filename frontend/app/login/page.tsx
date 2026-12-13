"use client";
import { useEffect, useState } from "react";
import Button from "@/components/button/Button";
import { Notice } from "@/components/Page";
import { request } from "@/lib/api";
import { homeFor, roles, User } from "@/lib/types";
export default function Login() {
  const [users, setUsers] = useState<User[]>([]),
    [selected, setSelected] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [sso, setSso] = useState("");
  useEffect(() => {
    request<User[]>("/auth/dev-users")
      .then(async (rows) => {
        if (!rows.length) {
          const { base, service } = await request<{base: string; service: string}>("/auth/config");
          const target = new URL("auth", base.replace(/\/?$/, "/"));
          target.searchParams.set("service_name", service);
          target.searchParams.set("return_url", location.origin + "/py/auth-redirect");
          setSso(target.toString());
          return;
        }
        setUsers(rows);
        setSelected(String(rows[0]?.id || ""));
      })
      .catch(() =>
        setError(
          "Не удалось получить настройки входа.",
        ),
      );
  }, []);
  async function login() {
    setBusy(true);
    try {
      const user = await request<User>("/auth/dev-login", "POST", {
        user_id: Number(selected),
      });
      window.location.assign("/py" + homeFor(user.role));
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="login-card">
      <img src="/py/mpu_logo_l.png" width="220" alt="Московский Политех" />
      <h1>Проверка остаточных знаний</h1>
      {sso && <Button title="Войти через университет" color="btn-blue" onClick={() => location.assign(sso)} />}
      {users.length > 0 && <p>Локальный стенд. Выберите сотрудника для входа.</p>}
      <Notice text={error} error />
      {users.length > 0 && (
        <>
          <label className="native-field">
            Сотрудник
            <select
            aria-label="Сотрудник"
              value={selected}
              onChange={(event) => setSelected(event.target.value)}
            >
              {users.map((user) => (
                <option key={user.id} value={user.id}>
                  {user.full_name} — {roles[user.role]}
                </option>
              ))}
            </select>
          </label>
          <Button
            title="Войти"
            color="btn-blue"
            disabled={busy || !selected}
            onClick={login}
          />
        </>
      )}
    </main>
  );
}
