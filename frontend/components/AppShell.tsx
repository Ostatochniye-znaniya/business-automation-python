"use client";
import {
  PieChart,
  FileText,
  Users,
  BookOpen,
  Settings,
  CalendarDays,
  GraduationCap,
  ClipboardList,
} from "lucide-react";
import Navbar from "./navbar/Navbar";
import { useUser } from "@/contexts/UserContext";
const lpr = [
  { label: "Статистика", href: "/lpr/statistics", icon: PieChart },
  { label: "Приказы", href: "/lpr/order", icon: FileText },
  { label: "Списки рекомендуемых групп", href: "/lpr/list", icon: Users },
  { label: "Отчёты", href: "/lpr/report", icon: BookOpen },
  { label: "Права доступа", href: "/access-rights", icon: Settings },
  { label: "Настройка дат", href: "/lpr/settings/dates", icon: CalendarDays },
  { label: "Периоды и справочники", href: "/lpr/settings", icon: CalendarDays },
];
const assessments = { label: "Импорт оценок", href: "/assessments", icon: FileText };
const hod = [
  { label: "Статистика", href: "/hod/statistics", icon: PieChart },
  { label: "Выбор групп", href: "/hod/groups", icon: Users },
  { label: "Выбор дисциплин", href: "/hod/disciplines", icon: BookOpen },
  { label: "Выбор преподавателей", href: "/hod/teachers", icon: GraduationCap },
  assessments,
];
const admin = [
  ...lpr,
  { label: "Проверки", href: "/admin/checks", icon: ClipboardList },
];
export default function AppShell({ children }: { children: React.ReactNode }) {
  const { userData } = useUser();
  const links =
    userData?.role === "TEACHER"
      ? [
          { label: "Статистика", href: "/teacher/statistics", icon: PieChart },
          {
            label: "Согласование дат",
            href: "/teacher/dates",
            icon: CalendarDays,
          },
          { label: "Отчёты", href: "/teacher/report", icon: FileText },
        ]
      : userData?.role === "DEPARTMENT_HEAD"
        ? [
            { label: "Статистика", href: "/dof/statistics", icon: PieChart },
            {
              label: "Рассмотрение документов",
              href: "/dof/documents",
              icon: FileText,
            },
            {
              label: "Графики ПОЗ",
              href: "/dof/schedules",
              icon: CalendarDays,
            },
          ]
        : userData?.role === "DEPARTMENT_RESPONSIBLE"
          ? [
              { label: "Статистика", href: "/hod/statistics", icon: PieChart },
              {
                label: "Составление графика",
                href: "/rod/schedule",
                icon: CalendarDays,
              },
              {
                label: "Выбор групп и дисциплин",
                href: "/hod/groups",
                icon: BookOpen,
              },
            ]
          : userData?.role === "CHAIR_HEAD"
            ? hod
            : userData?.role === "CHAIR_RESPONSIBLE"
              ? [assessments]
              : userData?.role === "GUEST"
                ? []
                : userData?.role === "ADMIN"
                  ? admin
                  : lpr;
  return (
    <div className="bg-container">
      <Navbar title="Проверка остаточных знаний" linkOptions={links} />
      {children}
    </div>
  );
}
