"use client";

import { API } from "@/lib/api";
import ClosureSummary from "@/components/statistics/ClosureSummary";
import ReviewHistory from "@/components/ReviewHistory";
import { useEffect, useRef, useState } from "react";
import { AlertCircle, Check, Clock, Download } from "lucide-react";
import Button from "@/components/button/Button";
import Capsule from "@/components/capsule/Capsule";
import Dropdown from "@/components/dropdown/Dropdown";
import Modal from "@/components/modal/Modal";
import SegmentedToggle from "@/components/toggle/SegmentedToggle";
import { DocumentApiError, type FilterOption } from "@/services/documents";
import { getReportSubmissionProgress, type ReportSubmissionProgress } from "@/services/statistics";
import {
  importHistoricalReport, createAnalyticalReport, downloadAnalyticalReport, downloadLprReport, getAnalyticalReportFilters,
  getAnalyticalReports, getLprReportFile, getLprReportFilters, getLprReports, reviewLprReport,
  type AnalyticalReport, type AnalyticalReportFilterOptions, type LprReport, type LprReportFilterOptions,
} from "@/services/lprReports";
import styles from "./page.module.css";

const STATUS_VIEW = {
  pending: { variant: "warning", icon: <Clock size={16} /> },
  signed: { variant: "success", icon: <Check size={16} /> },
  rejected: { variant: "danger", icon: <AlertCircle size={16} /> },
} as const;

const withAny = (options: FilterOption[] | undefined, label: string) => [
  { value: "", label }, ...(options ?? []),
];

function Status({ report, inCell = false }: { report: LprReport; inCell?: boolean }) {
  const view = STATUS_VIEW[report.status] ?? STATUS_VIEW.pending;
  if (inCell) return <span className={styles.statusLabel}>{view.icon}{report.statusLabel}</span>;
  return <Capsule variant={view.variant} icon={view.icon} className={styles.capsule}>{report.statusLabel}</Capsule>;
}

function keepOrder(previous: LprReport[], next: LprReport[]): LprReport[] {
  const positions = new Map(previous.map((row, index) => [row.id, index]));
  return [...next].sort((a, b) => (positions.get(a.id) ?? Number.MAX_SAFE_INTEGER)
    - (positions.get(b.id) ?? Number.MAX_SAFE_INTEGER));
}

export default function LprReportPage() {
  const [activeSection, setActiveSection] = useState<"teachers" | "summary">("teachers");
  const [items, setItems] = useState<LprReport[]>([]);
  const [options, setOptions] = useState<LprReportFilterOptions | null>(null);
  const [summaryOptions, setSummaryOptions] = useState<AnalyticalReportFilterOptions | null>(null);
  const [summaryItems, setSummaryItems] = useState<AnalyticalReport[]>([]);
  const [reportProgress, setReportProgress] = useState<ReportSubmissionProgress | null>(null);
  const [progressLoadedQuery, setProgressLoadedQuery] = useState("");
  const [progressError, setProgressError] = useState("");
  const [summarySemester, setSummarySemester] = useState("");
  const [summarySearch, setSummarySearch] = useState("");
  const [summaryLoadedQuery, setSummaryLoadedQuery] = useState("");
  const [summaryFilterError, setSummaryFilterError] = useState("");
  const [summaryError, setSummaryError] = useState("");
  const [summaryNotice, setSummaryNotice] = useState("");
  const [summaryCreating, setSummaryCreating] = useState(false);
  const [summaryDownloading, setSummaryDownloading] = useState<number | null>(null);
  const [faculty, setFaculty] = useState("");
  const [department, setDepartment] = useState("");
  const [year, setYear] = useState("");
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [filterError, setFilterError] = useState("");
  const [notice, setNotice] = useState("");
  const [reload, setReload] = useState(0);
  const [selected, setSelected] = useState<LprReport | null>(null);
  const [comment, setComment] = useState("");
  const [modalError, setModalError] = useState("");
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [downloading, setDownloading] = useState<number | null>(null);
  const [preview, setPreview] = useState("");
  const [previewError, setPreviewError] = useState("");
  const lastQuery = useRef<string | null>(null);
  const rejectionField = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    void getLprReportFilters(faculty ? Number(faculty) : undefined, controller.signal).then(result => {
      if (!controller.signal.aborted) { setOptions(result); setFilterError(""); }
    }).catch(reason => {
      if (!controller.signal.aborted) setFilterError(reason instanceof Error ? reason.message : "Не удалось загрузить фильтры");
    });
    return () => controller.abort();
  }, [faculty, reload]);

  useEffect(() => {
    const controller = new AbortController();
    const key = JSON.stringify([faculty, department, year, status]);
    const changedFilter = lastQuery.current !== key;
    lastQuery.current = key;
    if (changedFilter) { setItems([]); setLoading(true); }
    void getLprReports({
      facultyId: faculty ? Number(faculty) : undefined,
      departmentId: department ? Number(department) : undefined,
      academicYear: year || undefined, status: status || undefined,
    }, controller.signal).then(result => {
      if (!controller.signal.aborted) {
        setItems(previous => changedFilter ? result : keepOrder(previous, result));
        setError("");
      }
    }).catch(reason => {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "Не удалось загрузить отчёты");
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [faculty, department, year, status, reload]);

  useEffect(() => {
    if (activeSection !== "summary") return;
    const controller = new AbortController();
    const queryKey = JSON.stringify([activeSection, summarySemester, reload]);
    void getReportSubmissionProgress(
      summarySemester ? Number(summarySemester) : undefined,
      controller.signal,
    ).then(result => {
      if (!controller.signal.aborted) {
        setReportProgress(result);
        setProgressError("");
      }
    }).catch(reason => {
      if (!controller.signal.aborted)
        setProgressError(reason instanceof Error ? reason.message : "Не удалось загрузить прогресс отчётов");
    }).finally(() => {
      if (!controller.signal.aborted) setProgressLoadedQuery(queryKey);
    });
    return () => controller.abort();
  }, [activeSection, summarySemester, reload]);

  useEffect(() => {
    const controller = new AbortController();
    void getAnalyticalReportFilters(controller.signal)
      .then(result => {
        if (!controller.signal.aborted) {
          setSummaryOptions(result);
          setSummaryFilterError("");
          const currentSemesterId = result.currentSemesterId?.toString();
          const defaultSemester = result.semesters.some(option => option.value === currentSemesterId)
            ? currentSemesterId!
            : result.semesters[0]?.value ?? "";
          setSummarySemester(current => result.semesters.some(option => option.value === current)
            ? current
            : defaultSemester);
        }
      })
      .catch(reason => {
        if (!controller.signal.aborted) {
          setSummaryFilterError(reason instanceof Error ? reason.message : "Не удалось загрузить периоды сводных отчётов");
        }
      });
    return () => controller.abort();
  }, [reload]);

  useEffect(() => {
    const controller = new AbortController();
    const queryKey = JSON.stringify([summarySemester, reload]);
    void getAnalyticalReports({
      semesterId: summarySemester ? Number(summarySemester) : undefined,
    }, controller.signal).then(result => {
      if (!controller.signal.aborted) {
        setSummaryItems(result);
        setSummaryError("");
      }
    }).catch(reason => {
      if (!controller.signal.aborted) {
        setSummaryError(reason instanceof Error ? reason.message : "Не удалось загрузить сводные отчёты");
      }
    }).finally(() => {
      if (!controller.signal.aborted) setSummaryLoadedQuery(queryKey);
    });
    return () => controller.abort();
  }, [summarySemester, reload]);

  useEffect(() => {
    const refresh = () => {
      if (document.visibilityState === "visible" && !busyRef.current) setReload(value => value + 1);
    };
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, []);

  // DOCX скачивается исходным файлом; PDF можно просмотреть прямо в окне.
  useEffect(() => {
    if (!selected?.fileName?.toLowerCase().endsWith(".pdf")) return;
    const controller = new AbortController();
    let url: string | undefined;
    void getLprReportFile(selected, controller.signal).then(file => {
      if (!controller.signal.aborted) { url = URL.createObjectURL(file); setPreview(url); }
    }).catch(reason => {
      if (!controller.signal.aborted) setPreviewError(reason instanceof Error ? reason.message : "Не удалось открыть файл");
    });
    return () => { controller.abort(); if (url) URL.revokeObjectURL(url); };
  }, [selected]);

  const open = (report: LprReport, reject = false) => {
    if (busyRef.current) return;
    setPreview(""); setPreviewError("");
    setSelected(report); setComment(report.status === "rejected" ? report.reviewComment ?? "" : "");
    setModalError("");
    if (reject) requestAnimationFrame(() => rejectionField.current?.focus());
  };
  const close = () => { if (!busyRef.current) setSelected(null); };

  const download = async (report: LprReport) => {
    setDownloading(report.id);
    setActionError("");
    try { await downloadLprReport(report); }
    catch (reason) {
      const message = reason instanceof Error ? reason.message : "Не удалось скачать отчёт";
      if (selected) setModalError(message); else setActionError(message);
      if (reason instanceof DocumentApiError && reason.status === 409) setReload(value => value + 1);
    } finally { setDownloading(null); }
  };

  const review = async (approved: boolean, report = selected) => {
    if (!report || report.status !== "pending" || busyRef.current) return;
    if (!approved && !comment.trim()) {
      setModalError("Опишите замечания проверки электронного отчёта.");
      rejectionField.current?.focus(); return;
    }
    busyRef.current = true; setBusy(true); setActionError(""); setModalError(""); setNotice("");
    try {
      const updated = await reviewLprReport(report, approved, comment.trim());
      setItems(previous => previous.map(row => row.id === updated.id ? updated : row));
      setSelected(null);
      setNotice(approved ? "Электронный отчёт принят." : "Отчёт отправлен на доработку. Преподаватель увидит замечания в своём списке.");
      setReload(value => value + 1);
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Не удалось сохранить решение";
      if (reason instanceof DocumentApiError && reason.status === 409) {
        setSelected(null); setActionError(message); setReload(value => value + 1);
      } else if (selected) setModalError(message); else setActionError(message);
    } finally { busyRef.current = false; setBusy(false); }
  };

  const importHistory = async (file: File) => {
    setSummaryCreating(true);
    setSummaryError("");
    setSummaryNotice("");
    try {
      const report = await importHistoricalReport(file);
      setSummaryOptions(await getAnalyticalReportFilters());
      setSummarySemester(String(report.semesterId));
      setReload(value => value + 1);
      setSummaryNotice(`Загружен отчёт за весну 2024 года. Групп — ${report.groupCount}.`);
    } catch (reason) {
      setSummaryError(reason instanceof Error ? reason.message : "Ошибка импорта PDF");
    } finally {
      setSummaryCreating(false);
    }
  };

  const createSummary = async () => {
    if (!summarySemester || summaryCreating) return;
    setSummaryCreating(true);
    setSummaryError("");
    setSummaryNotice("");
    try {
      const report = await createAnalyticalReport(Number(summarySemester));
      setSummaryItems(previous => [report, ...previous.filter(item => item.id !== report.id)]);
      setSummaryNotice(report.isImportedSource
        ? "Отчёт собран из сохранённых исторических агрегированных данных."
        : "Сводный аналитический отчёт сформирован и добавлен в список.");
    } catch (reason) {
      setSummaryError(reason instanceof Error ? reason.message : "Не удалось сформировать сводный отчёт");
    } finally {
      setSummaryCreating(false);
    }
  };

  const downloadSummary = async (report: AnalyticalReport) => {
    setSummaryDownloading(report.id);
    setSummaryError("");
    try {
      await downloadAnalyticalReport(report);
    } catch (reason) {
      setSummaryError(reason instanceof Error ? reason.message : "Не удалось скачать сводный отчёт");
    } finally {
      setSummaryDownloading(null);
    }
  };

  const visibleSummaryItems = summaryItems.filter(report =>
    `${report.fileName} ${report.period}`
      .toLocaleLowerCase("ru-RU")
      .includes(summarySearch.trim().toLocaleLowerCase("ru-RU")));
  const summaryQueryKey = JSON.stringify([summarySemester, reload]);
  const summaryLoading = summaryLoadedQuery !== summaryQueryKey;
  const progressQueryKey = JSON.stringify([activeSection, summarySemester, reload]);
  const progressLoading = progressLoadedQuery !== progressQueryKey;
  const selectedSummarySemester = summaryOptions?.semesters.find(option => option.value === summarySemester);
  const progressExpected = reportProgress?.expectedReports ?? 0;
  const submittedPercent = progressExpected > 0
    ? Math.min(100, (reportProgress?.submittedReports ?? 0) / progressExpected * 100)
    : 0;
  const signedPercent = progressExpected > 0
    ? Math.min(100, (reportProgress?.signedReports ?? 0) / progressExpected * 100)
    : 0;

  return (
    <div className="main-container">
      <p className="title text-bold">Отчёты преподавателей</p>
      <div className={`p-block-with-padding ${styles.tabs}`}>
        <SegmentedToggle options={[{ value: "teachers", label: "Отчёты преподавателей" }, { value: "summary", label: "Сводные отчёты" }]}
          value={activeSection} onChange={value => {
            if (value === "teachers" || value === "summary") setActiveSection(value);
          }} />
      </div>
      {activeSection === "teachers" ? <>
      <div className={styles.filters}>
        <Dropdown label="Факультет / институт" placeholder="Все факультеты" options={withAny(options?.faculties, "Все факультеты")}
          value={faculty} onChange={value => { setFaculty(value); setDepartment(""); setYear(""); }} />
        <Dropdown label="Кафедра" placeholder="Все кафедры" options={withAny(options?.departments, "Все кафедры")}
          value={department} onChange={setDepartment} />
        <Dropdown label="Учебный год" placeholder="Все годы" options={withAny(options?.academicYears, "Все годы")}
          value={year} onChange={setYear} />
        <Dropdown label="Статус" placeholder="Любой статус" options={withAny(options?.statuses, "Любой статус")}
          value={status} onChange={setStatus} />
      </div>
      {filterError && <p className={styles.error} role="alert">{filterError}</p>}
      {actionError && <p className={styles.error} role="alert">{actionError}</p>}
      {error && <p className={styles.error} role="alert">{error} <button className="modal-cancel" onClick={() => setReload(value => value + 1)}>Обновить список</button></p>}
      {notice && <p className={styles.notice} role="status">{notice}</p>}
      {loading ? <p className={styles.empty}>Загрузка…</p> : items.length === 0 ? (
        <p className={styles.empty}>{error ? "Список отчётов недоступен" : "Нет документов для отображения"}</p>
      ) : (
        <div className="table-wrapper">
          <table className="table-container" style={{ width: "100%" }}>
            <thead><tr><th>Учебный год</th><th>Код направления</th><th>Номер группы</th><th>Дисциплина</th>
              <th>ФИО преподавателя</th><th>Электронный отчёт</th><th>Бумажный отчёт</th><th>Скачать</th><th>Действия</th></tr></thead>
            <tbody>{items.map(report => (
              <tr key={report.id} className={styles.reportRow} tabIndex={busy ? -1 : 0}
                aria-label={`Открыть отчёт: ${report.groupNumber ?? "группа не указана"}, ${report.disciplineName ?? "дисциплина не указана"}`}
                aria-disabled={busy}
                onClick={event => {
                  if (event.target instanceof Element && event.target.closest("button, a, input, select, textarea")) return;
                  open(report);
                }}
                onKeyDown={event => {
                  if (event.target === event.currentTarget && (event.key === "Enter" || event.key === " ")) {
                    event.preventDefault();
                    open(report);
                  }
                }}>
                <td>{report.academicYear ?? "—"}</td><td>{report.studyProgramCode ?? "—"}</td><td>{report.groupNumber ?? "—"}</td>
                <td>{report.disciplineName ?? "—"}</td>
                <td>{report.teacherName ?? "—"}</td>
                <td className={`${styles.statusCell} ${styles[STATUS_VIEW[report.status].variant]}`}><Status report={report} inCell /></td>
                <td className={`${styles.statusCell} ${report.paperStatus === "submitted" ? styles.success : report.paperStatus === "pending" ? styles.warning : styles.neutral}`}>
                  <span className={styles.statusLabel}>{report.paperStatusLabel}</span>
                </td>
                <td><Button color={`btn-blue ${styles.button}`} onClick={() => void download(report)} disabled={downloading !== null} style={{ display: "inline-flex", alignItems: "center", gap: 8, padding: "8px 12px", border: "none" }}>
                  <Download size={18} />{downloading === report.id ? "Загрузка…" : "Скачать"}
                </Button></td>
                <td><div className={styles.actions}>
                  <Button title="Одобрить" color={`btn-green ${styles.button}`} disabled={busy || report.status !== "pending"} onClick={() => void review(true, report)} style={{ padding: "8px 12px", border: "none" }} />
                  <Button title="На доработку" color={`btn-red ${styles.button}`} disabled={busy || report.status !== "pending"} onClick={() => open(report, true)} style={{ padding: "8px 12px", border: "none" }} />
                </div></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      <Modal open={selected !== null} onClose={close}
        title={<>{selected?.groupNumber ? `Отчёт · группа ${selected.groupNumber}` : "Электронный отчёт"}<span className="modal-subtitle">{selected?.disciplineName}</span></>}
        footer={selected && <>
          <button className="modal-cancel" onClick={close} disabled={busy}>Закрыть</button>
          <Button color={`btn-blue ${styles.button}`} onClick={() => void download(selected)} disabled={downloading !== null}><Download size={16} /> Скачать</Button>
          {selected.status === "pending" && <>
            <Button title={busy ? "Сохранение…" : "На доработку"} color={`btn-red ${styles.button}`} disabled={busy} onClick={() => void review(false)} />
            <Button title="Одобрить" color={`btn-green ${styles.button}`} disabled={busy} onClick={() => void review(true)} />
          </>}
        </>}>
        {selected && <>
          <dl className={styles.details}>
            <div><dt>Преподаватель</dt><dd>{selected.teacherName ?? "—"}</dd></div>
            <div><dt>Кафедра</dt><dd>{selected.departmentName ?? "—"}</dd></div>
            <div><dt>Учебный год</dt><dd>{selected.academicYear ?? "—"}</dd></div>
            <div><dt>Статус</dt><dd><Status report={selected} /></dd></div>
            <div><dt>Сдано в электронном виде</dt><dd>{selected.doneInElectronicForm === true ? "Да" : "Нет"}</dd></div>
            <div><dt>Файл</dt><dd>{selected.fileName ?? "—"}</dd></div>
          </dl>
          <ReviewHistory key={selected.id} reportId={selected.id} />
          {selected.fileName?.toLowerCase().endsWith(".pdf") ? preview ? (
            <iframe src={preview} title="Электронный отчёт" className={styles.preview} />
          ) : <p>{previewError || "Загрузка документа…"}</p> : <p className={styles["file-hint"]}>Документ DOCX доступен по кнопке «Скачать».</p>}
          {selected.status === "pending" ? <div className={styles.comment}>
            <label htmlFor="report-review-comment">Замечания проверки электронного вида</label>
            <textarea id="report-review-comment" ref={rejectionField} value={comment} onChange={event => setComment(event.target.value)}
              maxLength={1000} disabled={busy} placeholder="Опишите нарушения для отправки отчёта на доработку" aria-invalid={Boolean(modalError)} aria-describedby={modalError ? "report-review-error" : undefined} />
          </div> : <div className={styles.comment}><strong>Замечания проверки электронного вида</strong><p className={styles["comment-text"]}>{selected.reviewComment ?? "Нет"}</p></div>}
          {modalError && <p className="modal-error" id="report-review-error" role="alert">{modalError}</p>}
        </>}
      </Modal>
      </> : <section aria-labelledby="summary-reports-title" className={styles.summarySection}>
        <div className={styles.summaryHeader}>
          <div>
            <h2 id="summary-reports-title">Сводные отчёты</h2>
            <p>Сформируйте отчёт по данным системы.</p>
          </div>
          <div className={styles.summaryActions}>
            <Button
              title={summaryCreating ? "Формирование…" : "Сформировать новый сводный отчёт"}
              color={`btn-blue ${styles.button}`}
              disabled={summaryCreating || !summarySemester}
              onClick={() => void createSummary()}
            />
          </div>
        </div>
        <div className={styles.summaryFilters}>
          <Dropdown
            label="Семестр для формирования"
            placeholder="Выберите семестр"
            options={summaryOptions?.semesters ?? []}
            value={summarySemester}
            onChange={setSummarySemester}
          />
        </div>
        <label>Исходный отчёт за весну 2024 года (PDF до 25 МБ)
          <input type="file" accept="application/pdf" disabled={summaryCreating} onChange={event => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void importHistory(file);
          }} />
        </label>
        {summarySemester && <a className="btn btn-blue" href={`${API}/exports/summary/${summarySemester}.csv`}>Скачать сводку (CSV)</a>}
        {summarySemester && <ClosureSummary key={summarySemester} semester={summarySemester} />}
        <section className={styles.progressSection} aria-labelledby="summary-progress-title">
          <div className={styles.progressHeader}>
            <div>
              <h2 id="summary-progress-title">Прогресс сдачи отчётов</h2>
              {selectedSummarySemester && <p>{selectedSummarySemester.label}</p>}
            </div>
          </div>
          {progressError && <p className={styles.error} role="alert">{progressError}</p>}
          {progressLoading ? <p className={styles.empty} role="status">Загрузка прогресса…</p> :
            reportProgress?.semesterId == null ? null : (
              <div className={styles.progressBody}>
                <div
                  className={styles.progressBar}
                  role="img"
                  aria-label={`Сдано ${reportProgress.submittedReports} из ${progressExpected}, подписано ${reportProgress.signedReports}`}
                >
                  <div className={styles.progressSubmitted} style={{ width: `${submittedPercent}%` }} />
                  <div className={styles.progressSigned} style={{ width: `${signedPercent}%` }} />
                </div>
                <div className={styles.progressLegend}>
                  <span><i className={styles.submittedSwatch} />Сдано: {reportProgress.submittedReports} / {progressExpected}</span>
                  <span><i className={styles.signedSwatch} />Подписано: {reportProgress.signedReports}</span>
                </div>
                {progressExpected === 0 && <p className={styles.progressUnavailable}>
                  Не удалось рассчитать план: на выбранном факультете нет профилей.
                </p>}
              </div>
            )}
        </section>
        {summaryOptions?.currentSemesterId == null && summaryOptions?.currentSemesterLabel && (
          <p className={styles.error} role="status">
            {summaryOptions.currentSemesterLabel} не найден в системе. Выберите другой период.
          </p>
        )}
        {!progressLoading && reportProgress && progressExpected > reportProgress.submittedReports && (
          <p className={styles.progressUnavailable} role="status">
            Не все отчёты сданы ({reportProgress.submittedReports} из {progressExpected}); информация в сводном отчёте будет неполной.
          </p>
        )}
        {summaryFilterError && <p className={styles.error} role="alert">{summaryFilterError}</p>}
        {summaryError && <p className={styles.error} role="alert">
          {summaryError} <button className="modal-cancel" onClick={() => setReload(value => value + 1)}>Обновить список</button>
        </p>}
        {summaryNotice && <p className={styles.notice} role="status">{summaryNotice}</p>}
        <label className={styles.summarySearch}>
          <input
            type="search"
            aria-label="Поиск по сводным отчётам"
            value={summarySearch}
            onChange={event => setSummarySearch(event.target.value)}
            placeholder="Поиск по названию или периоду"
          />
        </label>
        {summaryLoading ? <p className={styles.empty}>Загрузка сводных отчётов…</p> :
          visibleSummaryItems.length === 0 ? (
            <div className={styles.summaryEmpty}>
              <h3>{summaryItems.length === 0 ? "Сводных отчётов пока нет" : "Ничего не найдено"}</h3>
              <p>{summaryItems.length === 0
                ? "Выберите семестр и сформируйте отчёт — после этого он появится в этом списке."
                : "Измените поисковый запрос."}</p>
            </div>
          ) : (
            <div className="table-wrapper">
              <table className="table-container" style={{ width: "100%" }}>
                <thead><tr><th>Название</th><th>Период</th><th>Сформирован</th><th>Файл</th></tr></thead>
                <tbody>{visibleSummaryItems.map(report => (
                  <tr key={report.id}>
                    <td>{report.fileName.replace(/\.pdf$/i, "").replaceAll("_", " ")}</td>
                    <td>{report.period}</td>
                    <td>{new Date(report.createdAt).toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" })}</td>
                    <td><Button
                      color={`btn-blue ${styles.button}`}
                      disabled={summaryDownloading !== null}
                      onClick={() => void downloadSummary(report)}
                    >
                      <Download size={16} />{summaryDownloading === report.id ? "Загрузка…" : "Скачать"}
                    </Button></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
      </section>}
    </div>
  );
}
