"use client";

import { usePathname } from "next/navigation";
import {
  Activity, BookOpen, CalendarDays, FileText, GraduationCap, Handshake,
  PieChart, Settings, ShieldCheck, Terminal, Users,
} from "lucide-react";
import { useUser } from "@/contexts/UserContext";
import Navbar, { type LinkOption } from "./navbar/Navbar";
import Notifications from "./Notifications";

const catalogs = { label: "Семестры и справочники", href: "/lpr/settings", icon: CalendarDays };
const directory = { label: "Учебные связи", href: "/teaching-directory", icon: BookOpen };
const access = { label: "Пользователи и роли", href: "/access-rights", icon: ShieldCheck };
const planning = { label: "Рекомендуемые группы", href: "/lpr/recommendations", icon: Users };
const reports = { label: "Отчёты", href: "/lpr/report", icon: FileText };
const groups = { label: "Учебные группы", href: "/lpr/list", icon: Users };
const orders = { label: "Приказы", href: "/lpr/order", icon: FileText };
const statistics = { label: "Статистика", href: "/lpr/statistics", icon: PieChart };

const menus: Record<string, LinkOption[]> = {
  admin: [
    { label: "Бизнес-процессы", href: "/admin/processes", icon: Activity },
    access,
    { label: "Заявки на доступ", href: "/admin/access-requests", icon: Users },
    catalogs, directory, groups, planning, orders, reports, statistics,
    { label: "Журнал действий", href: "/admin/audit-logs", icon: FileText },
    { label: "Технические логи", href: "/admin/tech-logs", icon: Terminal },
    { label: "Настройки системы", href: "/admin/settings", icon: Settings },
  ],
  lpr: [statistics, orders, catalogs, directory, groups, planning, reports, access],
  hod: [
    { label: "Статистика кафедры", href: "/hod/statistics", icon: PieChart },
    { label: "Выбор групп", href: "/hod/groups", icon: Users },
    { label: "Выбор дисциплин", href: "/hod/disciplines", icon: BookOpen },
    { label: "Выбор преподавателей", href: "/hod/teachers", icon: GraduationCap },
  ],
  rod: [
    { label: "Статистика факультета", href: "/dof/statistics", icon: PieChart },
    { label: "Составление графика", href: "/dof/schedule", icon: CalendarDays },
    { label: "Рассмотрение документов", href: "/dof/documents", icon: FileText },
  ],
  department_responsible: [
    { label: "Статистика подразделения", href: "/rod/statistics", icon: PieChart },
    { label: "График", href: "/rod/schedule", icon: CalendarDays },
  ],
  teacher: [
    { label: "Тестирования на согласование", href: "/teacher/dates", icon: CalendarDays },
    { label: "Отчёты преподавателя", href: "/teacher/report", icon: FileText },
  ],
  student: [{ label: "Моё расписание", href: "/student/main", icon: CalendarDays }],
  guest: [{ label: "Приветствие", href: "/guest", icon: Handshake }],
};

export default function AppShell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const user = useUser();
  const links = [...new Set(user.roleSlugs.flatMap(role => menus[role] ?? []))];
  if (!links.length) links.push(...menus.guest);
  const allowed = path === "/" || links.some(link => link.href === path);
  return (
    <div className="bg-container">
      <Navbar linkOptions={links} />
      {allowed && path.startsWith("/teacher/") && <Notifications />}
      {allowed && path.startsWith("/hod/") && <Notifications department />}
      {allowed ? children : <main className="main-container" role="alert">Нет доступа к разделу.</main>}
    </div>
  );
}
