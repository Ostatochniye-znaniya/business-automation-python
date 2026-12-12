import { NEXT_PUBLIC_ADMIN_AUTH_BASE, NEXT_PUBLIC_SERVICE_NAME } from "@/config";
import { request } from "./api";
import type { User } from "./types";

const homes: Record<string, string> = {
  admin: "/admin/processes",
  teacher: "/teacher/dates",
  hod: "/hod/statistics",
  lpr: "/lpr/statistics",
  rod: "/dof/statistics",
  department_responsible: "/rod/statistics",
  student: "/student/main",
  guest: "/guest",
};

export function homeFor(user: User) {
  return homes[user.roleSlug] ?? "/guest";
}

export function requireLogin() {
  const { pathname, search } = window.location;
  if (pathname !== "/py" && pathname !== "/py/") {
    sessionStorage.setItem("returnAfterLogin", pathname + search);
  }
  window.location.replace("/py/login");
}

export function finishLogin(user: User) {
  const target = sessionStorage.getItem("returnAfterLogin");
  sessionStorage.removeItem("returnAfterLogin");
  window.location.replace(target?.startsWith("/py/") ? target : "/py" + homeFor(user));
}

export function signIn() {
  const target = new URL("auth", NEXT_PUBLIC_ADMIN_AUTH_BASE.replace(/\/?$/, "/"));
  target.searchParams.set("service_name", NEXT_PUBLIC_SERVICE_NAME);
  target.searchParams.set("return_url", window.location.origin + "/py/auth-redirect");
  window.location.assign(target.toString());
}

export async function logout() {
  await request("/auth/logout", "POST");
  sessionStorage.removeItem("returnAfterLogin");
  window.location.replace("/py/login");
}
