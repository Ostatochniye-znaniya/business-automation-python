"use client";

import { useEffect, useState } from "react";
import { Eye } from "lucide-react";
import Modal from "@/components/modal/Modal";
import { useUser } from "@/contexts/UserContext";
import { request } from "@/lib/api";
import type { AdminUser, UserFilters } from "@/services/adminUsers";

type Change = {
  id: number;
  changed_at: string;
  changed_by_name: string;
  previous_roles: string | null;
  new_roles: string | null;
  reason: string | null;
};

function roleNames(value: string | null, roles: UserFilters["roles"]) {
  if (!value) return "Гость";
  try {
    const ids: unknown = JSON.parse(value);
    if (Array.isArray(ids)) {
      return ids.map(id => roles.find(role => Number(role.value) === id)?.label ?? id).join(", ") || "Гость";
    }
  } catch {
    // Earlier changes can contain the role names as plain text.
  }
  return value;
}

export function EmployeeCardModal({ user, roles }: { user: AdminUser; roles: UserFilters["roles"] }) {
  const [open, setOpen] = useState(false);
  const [changes, setChanges] = useState<Change[]>();
  const [error, setError] = useState("");
  const canReadHistory = useUser().roleSlugs.includes("admin");
  useEffect(() => {
    if (!open || !canReadHistory) return;
    const controller = new AbortController();
    setError("");
    setChanges(undefined);
    request<Change[]>(`/admin/users/${user.id}/role-history`, "GET", undefined, controller.signal)
      .then(setChanges)
      .catch(reason => { if (!controller.signal.aborted) setError(reason.message); });
    return () => controller.abort();
  }, [open, canReadHistory, user.id]);

  return <>
    <button type="button" aria-label={`Карточка сотрудника ${user.name}`} onClick={() => setOpen(true)}>
      <Eye size={18} />
    </button>
    <Modal title="Карточка сотрудника" open={open} onClose={() => setOpen(false)}>
      <h3>{user.name || "Имя не указано"}</h3>
      <p>{user.email}</p>
      <p>{user.faculty}</p>
      <p>{user.role}</p>
      {canReadHistory && <>
        <h3>История ролей</h3>
        {error && <p role="alert">{error}</p>}
        {changes?.length === 0 && <p>Изменений нет</p>}
        <ol>{changes?.map(change => (
          <li key={change.id}>
            {new Date(change.changed_at + "Z").toLocaleString("ru-RU")} · {change.changed_by_name}
            <p>{roleNames(change.previous_roles, roles)} → {roleNames(change.new_roles, roles)}</p>
            {change.reason && <p>{change.reason}</p>}
          </li>
        ))}</ol>
      </>}
    </Modal>
  </>;
}
