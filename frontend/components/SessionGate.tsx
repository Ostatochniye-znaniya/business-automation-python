"use client";
import { useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useUser } from "@/contexts/UserContext";
import { homeFor } from "@/lib/types";
import AppShell from "./AppShell";

const allowedRoles: Record<string, string[]> = {
  admin: ["ADMIN"],
  assessments: ["CHAIR_HEAD", "CHAIR_RESPONSIBLE"],
  lpr: ["ADMIN", "LPR"],
  dof: ["DEPARTMENT_HEAD"],
  hod: ["CHAIR_HEAD", "DEPARTMENT_RESPONSIBLE", "ADMIN", "LPR"],
  rod: ["DEPARTMENT_RESPONSIBLE", "ADMIN", "LPR"],
  teacher: ["TEACHER"],
  "access-rights": ["ADMIN", "LPR"],
  guest: ["GUEST"],
};

export default function SessionGate({
  children,
}: {
  children: React.ReactNode;
}) {
  const { userData, loading } = useUser();
  const path = usePathname(),
    router = useRouter();
  const publicPage = path === "/login" || path === "/auth-redirect";
  const allowed = allowedRoles[path.split("/")[1]];
  const denied = Boolean(userData && allowed && !allowed.includes(userData.role));
  useEffect(() => {
    if (loading || publicPage) return;
    if (!userData) {
      router.replace("/login");
      return;
    }
    if (denied) router.replace(homeFor(userData.role));
  }, [userData, loading, publicPage, denied, router]);
  if (!publicPage && (loading || !userData || denied))
    return <p className="session-loading">Загрузка…</p>;
  return publicPage ? children : <AppShell>{children}</AppShell>;
}
