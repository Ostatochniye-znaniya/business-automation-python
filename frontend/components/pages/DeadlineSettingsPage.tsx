"use client";
import Link from "next/link";
import Page from "@/components/Page";
import { useOrderCalendar, usePeriod } from "@/lib/hooks";
import OrderDeadlines, { LoadError } from "./OrderDeadlines";
import styles from "./DeadlineSettingsPage.module.css";

function semesterLabel(academicYear: string, semester: number): string {
  const [startYear, endYear] = academicYear.split("/");
  const year = semester === 1 ? startYear : endYear || startYear;
  return `${semester === 1 ? "Осень" : "Весна"} ${year}`;
}

export default function DeadlineSettingsPage() {
  const periods = usePeriod({ syncUrl: true });
  const calendar = useOrderCalendar(periods.id);

  return (
    <Page title="Настройки доступа">
      <section className={styles.card} aria-label="Настройка дат">
        <nav className={styles.tabs} aria-label="Настройки доступа">
          <Link className={styles.tab} href="/access-rights">
            Настройка ролей
          </Link>
          <Link
            className={`${styles.tab} ${styles.activeTab}`}
            href="/lpr/settings/dates"
            aria-current="page"
          >
            Настройка дат
          </Link>
        </nav>
        <label className={styles.semester}>
          <span>Семестр</span>
          <select
            aria-label="Семестр"
            disabled={!periods.data.length}
            value={periods.id}
            onChange={(event) => periods.setId(event.target.value)}
          >
            {periods.data.map((period) => (
              <option key={period.id} value={period.id}>
                {semesterLabel(period.academic_year, period.semester)}
              </option>
            ))}
          </select>
        </label>
        {periods.loading ? (
          <p className={styles.status} role="status">
            Загрузка семестров…
          </p>
        ) : periods.error ? (
          <LoadError text="Не удалось загрузить семестры." retry={periods.reload} />
        ) : periods.data.length === 0 ? (
          <p className={styles.status} role="status">
            Семестры пока не добавлены.
          </p>
        ) : !periods.selected ? (
          <p className={styles.status} role="status">
            Выберите семестр.
          </p>
        ) : (
          <OrderDeadlines calendar={calendar} />
        )}
      </section>
    </Page>
  );
}
