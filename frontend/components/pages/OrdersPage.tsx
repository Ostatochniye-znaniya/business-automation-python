"use client";
import { useRef, useState } from "react";
import { Eye } from "lucide-react";
import styles from "./OrdersPage.module.css";
import Page, { Notice } from "@/components/Page";
import Table from "@/components/table/Table";
import Button from "@/components/button/Button";
import Modal from "@/components/modal/Modal";
import { download, request } from "@/lib/api";
import { useAction, useList, usePeriod } from "@/lib/hooks";
import { useUser } from "@/contexts/UserContext";

type Order = {
  id?: number;
  title: string;
  number: string | null;
  year: string;
  semester: string;
  date: string | null;
  draft: boolean;
  status: "draft" | "project" | "issued";
  has_file?: boolean;
  imported?: boolean;
  paper_reports_required?: boolean;
  period_id: number | null;
  details: Record<string, string>;
};
const blank = (): Order => ({
  title: "О проведении проверки остаточных знаний обучающихся",
  number: "",
  year: "",
  semester: "Осень",
  date: "",
  draft: true,
  status: "draft",
  period_id: null,
  details: {},
});
const officials = [
  ["bossControl", "Начальник отдела контроля образовательного процесса"],
  ["bossMethod", "Начальник центра по учебно-методической работе"],
];
const publishedOrderWarning =
  "Изменения сохранятся в карточке приказа. Утверждённый PDF останется прежним. Продолжить?";
const statusNames = { draft: "Черновик", project: "Проект", issued: "Утвержден" };

export default function OrdersPage() {
  const orders = useList<Order>("/orders"),
    periods = usePeriod(),
    action = useAction();
  const { userData } = useUser();
  const isLpr = userData?.role === "LPR" || !!userData?.role_slugs?.includes("lpr");
  const [editing, setEditing] = useState<Order | null>(null),
    [search, setSearch] = useState(""),
    [editingPublished, setEditingPublished] = useState(false),
    [importFile, setImportFile] = useState<File | null>(null),
    [importWarning, setImportWarning] = useState("");
  const form = useRef<HTMLFormElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const isIssued = editing?.status === "issued";
  const locked = isIssued && !editingPublished;
  const willApprove = isIssued || (isLpr && !!editing?.number?.trim());
  const willSaveDraft = !willApprove;
  const requiresGeneratedFields = willApprove && !importFile && !editing?.imported;
  const selectedPeriod = periods.data.find(
    (row) => row.id === editing?.period_id,
  );
  const paper = editing?.paper_reports_required ?? selectedPeriod?.paper_reports_required ?? false;
  const rows = orders.data.filter((row) =>
    `${statusNames[row.status]} ${row.title} ${row.number || ""} ${row.year}`
      .toLowerCase()
      .includes(search.toLowerCase()),
  );

  function detailRow(key: string, label: string, type: string) {
    if (!editing) return null;
    const id = `order-${key}`;
    return (
      <tr key={key}>
        <th scope="row">
          <label htmlFor={id}>{label}</label>
        </th>
        <td>
          <input
            id={id}
            required={!!requiresGeneratedFields}
            type={type}
            maxLength={type === "text" ? 200 : undefined}
            disabled={locked}
            value={editing.details[key] || ""}
            onChange={(event) =>
              setEditing({
                ...editing,
                details: { ...editing.details, [key]: event.target.value },
              })
            }
          />
        </td>
      </tr>
    );
  }

  function dateRangeRow(label: string, start: string, end: string) {
    if (!editing) return null;
    return (
      <tr>
        <th scope="row">{label}</th>
        <td>
          <div className={styles.dateRange}>
            {[
              [start, "Начало"],
              [end, "Конец"],
            ].map(([key, caption]) => (
              <label key={key} htmlFor={"order-" + key}>
                <span>{caption}</span>
                <input
                  id={"order-" + key}
                  aria-label={label + ": " + caption.toLowerCase()}
                  type="date"
                  required={!!requiresGeneratedFields}
                  disabled={locked}
                  value={editing.details[key] || ""}
                  onChange={(event) =>
                    setEditing({
                      ...editing,
                      details: {
                        ...editing.details,
                        [key]: event.target.value,
                      },
                    })
                  }
                />
              </label>
            ))}
          </div>
        </td>
      </tr>
    );
  }

  function openOrder(row: Order) {
    setEditing({ ...row, details: { ...row.details } });
    setEditingPublished(false);
    setImportFile(null);
    setImportWarning("");
  }

  function create() {
    const period = periods.selected;
    setEditing({
      ...blank(),
      period_id: period?.id || null,
      year: period?.academic_year || "",
      semester: period?.semester === 2 ? "Весна" : "Осень",
      paper_reports_required: period?.paper_reports_required ?? false,
    });
    setEditingPublished(false);
    setImportFile(null);
    setImportWarning("");
  }

  async function parseFile(file: File, replace: boolean) {
    const body = new FormData();
    body.append("file", file);
    const parsed = await request<Partial<Order> & { warning?: string }>("/orders/parse", "POST", body);
    const base = replace && editing ? editing : blank();
    const details = { ...parsed.details };
    const eventDate = details.eventsStartDate || parsed.date;
    const period = eventDate
      ? periods.data.find((p) => p.start_date <= eventDate && eventDate <= p.end_date)
      : undefined;
    setEditing({
      ...base,
      ...parsed,
      details,
      status: base.status === "issued" ? "issued" : "project",
      draft: false,
      period_id: period?.id || base.period_id || periods.selected?.id || null,
      year: period?.academic_year || base.year || periods.selected?.academic_year || "",
      semester: period ? (period.semester === 2 ? "Весна" : "Осень") : base.semester,
      paper_reports_required: replace
        ? base.paper_reports_required
        : (period || periods.selected)?.paper_reports_required ?? false,
    });
    setImportFile(file);
    setImportWarning(parsed.warning || "");
    setEditingPublished(false);
  }

  async function save() {
    if (!editing || locked || action.busy || !form.current?.reportValidity())
      return;
    if (!willSaveDraft && !editing.number?.trim())
      throw new Error("Укажите номер приказа");
    const details = { ...editing.details };
    if (!paper) delete details.paperReportDeadline;
    const payload = {
        ...editing,
        date: editing.date || null,
        status: willApprove ? "issued" : editing.status,
        draft: !willApprove && editing.status === "draft",
        paper_reports_required: paper,
        details,
    };
    if (importFile) {
      const body = new FormData();
      body.append("file", importFile);
      body.append("payload", JSON.stringify(payload));
      if (editing.id) body.append("oid", String(editing.id));
      await request("/orders/import", "POST", body);
    } else {
      await request(
        `/orders${editing.id ? `/${editing.id}` : ""}`,
        editing.id ? "PUT" : "POST",
        payload,
      );
    }
    setEditing(null);
    setEditingPublished(false);
    setImportFile(null);
    setImportWarning("");
    orders.reload();
    periods.reload();
  }

  function closeEditor() {
    if (
      locked ||
      confirm("Закрыть форму? Несохранённые изменения будут потеряны.")
    ) {
      setEditing(null);
      setEditingPublished(false);
      setImportFile(null);
      setImportWarning("");
    }
  }

  return (
    <Page title="Приказы">
      <Notice
        text={
          orders.error || periods.error || (action.failed ? action.notice : "")
        }
        error={!!orders.error || !!periods.error || action.failed}
      />
      <div className="row-actions">
        <Button
          title="Сформировать новый приказ"
          color="btn-blue"
          onClick={create}
        />
        <input
          ref={fileInput}
          type="file"
          accept=".pdf,application/pdf"
          hidden
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) action.run(() => parseFile(file, false));
          }}
        />
        <Button
          title="Загрузить приказ из PDF"
          color="btn-green"
          disabled={action.busy}
          onClick={() => fileInput.current?.click()}
        />
      </div>
      <label className="native-field">
        Поиск по номеру, названию, учебному году
        <input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </label>
      {!rows.length ? (
        <p className="notice">
          {orders.loading ? "Загрузка…" : "Приказы не найдены."}
        </p>
      ) : (
        <Table
          data={rows}
          columns={[
            { header: "№", accessor: (row) => row.number || "—" },
            {
              header: "Название",
              accessor: (row) => row.title,
            },
            { header: "Статус", accessor: (row) => statusNames[row.status] },
            { header: "Учебный год", accessor: (row) => row.year || "—" },
            { header: "Семестр", accessor: "semester" },
            {
              header: "Дата",
              accessor: (row) =>
                row.date ? row.date.split("-").reverse().join(".") : "—",
            },
            {
              header: "",
              accessor: (row) => (
                <div className="row-actions">
                  <button
                    type="button"
                    className={`btn btn-blue ${styles.viewButton}`}
                    aria-label={`Посмотреть приказ ${row.number || row.title}`}
                    aria-haspopup="dialog"
                    title="Посмотреть приказ"
                    onClick={() => openOrder(row)}
                  >
                    <Eye size={20} aria-hidden="true" />
                  </button>
                  {row.has_file && (
                    <Button
                      title="Скачать PDF"
                      color="btn-green"
                      onClick={() =>
                        action.run(() =>
                          download(
                            `/orders/${row.id}/file`,
                            `order-${row.number}.pdf`,
                          ),
                        )
                      }
                    />
                  )}
                </div>
              ),
            },
          ]}
        />
      )}
      <Modal
        open={!!editing}
        title={isIssued ? "Информация о приказе" : "Карточка приказа"}
        onClose={closeEditor}
      >
        {editing && (
          <form
            ref={form}
            className="form-grid"
            onSubmit={(event) => {
              event.preventDefault();
              action.run(save);
            }}
          >
            <Notice
              text={action.failed ? action.notice : ""}
              error={action.failed}
            />
            {!isIssued && (
              <>
                <p className="notice">
                  {willApprove
                    ? "При сохранении приказ будет утверждён."
                    : "Отметьте «Проект» для передачи проекта на утверждение ЛПР."}
                </p>
                <label className="native-field">
                  <span>
                    <input
                      type="checkbox"
                      checked={editing.status === "project"}
                      onChange={(event) =>
                        setEditing({
                          ...editing,
                          status: event.target.checked ? "project" : "draft",
                        })
                      }
                    />{" "}Проект
                  </span>
                </label>
                <label className="native-field">
                  {importFile ? `Выбран PDF: ${importFile.name}` : "Загрузить PDF в карточку"}
                  <input
                    type="file"
                    accept=".pdf,application/pdf"
                    disabled={action.busy}
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      event.target.value = "";
                      if (file) action.run(() => parseFile(file, true));
                    }}
                  />
                </label>
                {importFile && (
                  <p className={styles.hint}>
                    {importWarning || "Проверьте распознанные поля перед сохранением."}
                  </p>
                )}
              </>
            )}
            <table className={styles.parameters}>
              <thead>
                <tr>
                  <th scope="col">Параметр</th>
                  <th scope="col">Значение</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th scope="row">
                    <label htmlFor="order-date">Дата приказа</label>
                  </th>
                  <td>
                    <input
                      id="order-date"
                      type="date"
                      required={willApprove}
                      disabled={locked}
                      value={editing.date || ""}
                      onChange={(event) =>
                        setEditing({
                          ...editing,
                          date: event.target.value || null,
                        })
                      }
                    />
                  </td>
                </tr>
                <tr>
                  <th scope="row">
                    <label htmlFor="order-number">Номер приказа</label>
                  </th>
                  <td>
                    <input
                      id="order-number"
                      required={willApprove}
                      maxLength={50}
                      disabled={locked}
                      value={editing.number || ""}
                      onChange={(event) =>
                        setEditing({ ...editing, number: event.target.value })
                      }
                    />
                  </td>
                </tr>
                <tr>
                  <th scope="row">
                    <label htmlFor="order-title">Название</label>
                  </th>
                  <td>
                    <input
                      id="order-title"
                      required
                      maxLength={255}
                      disabled={locked}
                      value={editing.title}
                      onChange={(event) =>
                        setEditing({ ...editing, title: event.target.value })
                      }
                    />
                  </td>
                </tr>
                <tr>
                  <th scope="row">
                    <label htmlFor="order-period">
                      Семестр проведения проверки
                    </label>
                  </th>
                  <td>
                    <select
                      id="order-period"
                      required
                      disabled={locked}
                      value={editing.period_id || ""}
                      onChange={(event) => {
                        const period = periods.data.find(
                          (row) => row.id === Number(event.target.value),
                        );
                        setEditing({
                          ...editing,
                          period_id: period?.id || null,
                          year: period?.academic_year || "",
                          semester: period?.semester === 2 ? "Весна" : "Осень",
                          paper_reports_required: period?.paper_reports_required ?? false,
                        });
                      }}
                    >
                      <option value="">Выберите период</option>
                      {periods.data.map((row) => (
                        <option key={row.id} value={row.id}>
                          {row.name}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
                {dateRangeRow(
                  "Общий период мероприятий",
                  "eventsStartDate",
                  "eventsEndDate",
                )}
                {dateRangeRow(
                  "1 этап — подготовка",
                  "preparationStartDate",
                  "preparationEndDate",
                )}
                {dateRangeRow(
                  "2 этап — тестирование",
                  "testingStartDate",
                  "testingEndDate",
                )}
                {detailRow(
                  "seminarDate",
                  "Обучающий онлайн-семинар для сотрудников",
                  "date",
                )}
                {detailRow(
                  "electronicReportDeadline",
                  "Сдача электронных отчётов до",
                  "date",
                )}
                <tr>
                  <th scope="row">
                    <label htmlFor="order-paper-required">Сдача бумажного отчёта</label>
                  </th>
                  <td>
                    <input
                      id="order-paper-required"
                      className={styles.checkbox}
                      type="checkbox"
                      checked={paper}
                      disabled={locked}
                      onChange={(event) =>
                        setEditing({
                          ...editing,
                          paper_reports_required: event.target.checked,
                          details: event.target.checked
                            ? editing.details
                            : Object.fromEntries(
                                Object.entries(editing.details).filter(([key]) => key !== "paperReportDeadline"),
                              ),
                        })
                      }
                    />
                  </td>
                </tr>
                {paper &&
                  detailRow(
                    "paperReportDeadline",
                    "Сдача бумажных отчётов до",
                    "date",
                  )}
                {dateRangeRow(
                  "Анкетирование",
                  "surveyStartDate",
                  "surveyEndDate",
                )}
                {detailRow(
                  "surveySummaryDate",
                  "Сводный отчёт по анкетированию до",
                  "date",
                )}
                {dateRangeRow(
                  "Сводный отчёт / 3 этап — обработка результатов",
                  "resultsProcessingStartDate",
                  "checkSummaryDate",
                )}
                {officials.map(([key, label]) => detailRow(key, label, "text"))}
              </tbody>
            </table>
            <div className="row-actions">
              <button
                type="button"
                className="modal-cancel"
                onClick={closeEditor}
              >
                Отмена
              </button>
              {locked ? (
                <>
                  {isLpr && (
                    <Button
                      title="Редактировать"
                      color="btn-blue"
                      onClick={() => {
                        if (confirm(publishedOrderWarning)) {
                          setEditingPublished(true);
                        }
                      }}
                    />
                  )}
                  <Button
                    title="Скачать PDF с приложениями"
                    color="btn-green"
                    onClick={() =>
                      action.run(() =>
                        download(
                          `/orders/${editing.id}/file`,
                          `order-${editing.number}.pdf`,
                        ),
                      )
                    }
                  />
                </>
              ) : (
                <>
                  <Button
                    title={
                      isIssued
                        ? "Сохранить изменения"
                        : willApprove
                          ? "Утвердить приказ"
                          : editing.status === "project"
                            ? "Сохранить проект"
                            : "Сохранить черновик"
                    }
                    color="btn-blue"
                    disabled={
                      action.busy || !editing.title.trim() || !selectedPeriod
                    }
                    onClick={() => action.run(save)}
                  />
                  {editing.id && !isIssued && (
                    <Button
                      title="Удалить"
                      color="btn-red"
                      disabled={action.busy}
                      onClick={() => {
                        if (confirm("Удалить карточку приказа?"))
                          action.run(async () => {
                            await request(`/orders/${editing.id}`, "DELETE");
                            setEditing(null);
                            orders.reload();
                          });
                      }}
                    />
                  )}
                </>
              )}
            </div>
          </form>
        )}
      </Modal>
    </Page>
  );
}
