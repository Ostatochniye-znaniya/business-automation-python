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
  period_id: null,
  details: {},
});
const detailFields = [
  [
    "bossControl",
    "Начальник отдела контроля образовательного процесса",
    "text",
  ],
  ["bossMethod", "Начальник центра по учебно-методической работе", "text"],
  ["preparationStartDate", "Начало подготовительного этапа", "date"],
  ["preparationEndDate", "Окончание подготовительного этапа", "date"],
  ["testingStartDate", "Начало тестирования", "date"],
  ["testingEndDate", "Окончание тестирования", "date"],
  ["resultsProcessingStartDate", "Начало обработки результатов", "date"],
  ["electronicReportDeadline", "Сдача электронных отчётов до", "date"],
];
const publishedOrderWarning =
  "Изменения, которые вы внесёте в интерфейсе данного приложения, не могут быть отображены в уже утверждённом документе. Хотите ли вы продолжить изменение данной записи?";

export default function OrdersPage() {
  const orders = useList<Order>("/orders"),
    periods = usePeriod(),
    action = useAction();
  const { userData } = useUser();
  const isLpr = userData?.role === "LPR";
  const [editing, setEditing] = useState<Order | null>(null),
    [search, setSearch] = useState(""),
    [editingPublished, setEditingPublished] = useState(false),
    [confirmPublishedEdit, setConfirmPublishedEdit] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const isIssued = !!editing?.id && !editing.draft;
  const locked = isIssued && !editingPublished;
  const willSaveDraft =
    !isIssued && (!editing?.number?.trim() || !editing?.date);
  const selectedPeriod = periods.data.find(
    (row) => row.id === editing?.period_id,
  );
  const paperSetting = editing?.details.paperReportsRequired;
  const paper = paperSetting === undefined
    ? !isIssued && !!selectedPeriod?.paper_reports_required
    : paperSetting === "true";
  const rows = orders.data.filter((row) =>
    `${row.draft ? "Черновик - " : ""}${row.title} ${row.number || ""} ${row.year}`
      .toLowerCase()
      .includes(search.toLowerCase()),
  );

  function detailRow(key: string, label: string, type: string) {
    if (!editing) return null;
    const id = `order-${key}`;
    return (
      <tr key={key}>
        <th scope="row"><label htmlFor={id}>{label}</label></th>
        <td>
            <input
              id={id}
              required={!willSaveDraft}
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

  function openOrder(row: Order) {
    setEditing({ ...row, details: { ...row.details } });
    setEditingPublished(false);
    setConfirmPublishedEdit(false);
  }

  function create() {
    const period = periods.selected;
    setEditing({
      ...blank(),
      period_id: period?.id || null,
      year: period?.academic_year || "",
      semester: period?.semester === 2 ? "Весна" : "Осень",
    });
    setEditingPublished(false);
    setConfirmPublishedEdit(false);
  }

  async function save() {
    if (!editing) return;
    const draft = !isIssued && (!editing.number?.trim() || !editing.date);
    if (!draft && !form.current?.reportValidity()) return;
    if (!draft && !isIssued && !confirm("Сформировать приказ?")) return;
    await request(
      `/orders${editing.id ? `/${editing.id}` : ""}`,
      editing.id ? "PUT" : "POST",
      {
        ...editing,
        date: editing.date || null,
        draft,
        details: { ...editing.details, paperReportsRequired: String(paper) },
      },
    );
    setEditing(null);
    setEditingPublished(false);
    setConfirmPublishedEdit(false);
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
      setConfirmPublishedEdit(false);
    }
  }

  return (
    <Page title="Приказы">
      <Notice
        text={orders.error || periods.error || action.notice}
        error={!!orders.error || !!periods.error || action.failed}
      />
      <div className="row-actions">
        <Button
          title="Создать приказ"
          color="btn-blue"
          onClick={create}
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
              accessor: (row) =>
                `${row.draft ? "Черновик - " : ""}${row.title}`,
            },
            { header: "Учебный год", accessor: (row) => row.year || "—" },
            { header: "Семестр", accessor: "semester" },
            {
              header: "Дата",
              accessor: (row) =>
                row.date
                  ? new Date(row.date).toLocaleDateString("ru-RU")
                  : "—",
            },
            {
              header: "",
              accessor: (row) => (
                <div className="row-actions">
                  <Button
                    title="Подробнее"
                    color="btn-blue"
                    onClick={() => openOrder(row)}
                  >
                    <Eye size={18} aria-hidden="true" />
                  </Button>
                  {!row.draft && (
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
        title={isIssued ? "Информация о приказе" : "Формирование приказа"}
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
            <Notice text={action.notice} error={action.failed} />
            {!isIssued && (
              <p className="notice">
                Если не указать номер приказа или дату, запись сохранится как
                черновик. Если указать оба значения, будет сформирован приказ.
              </p>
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
                  <th scope="row"><label htmlFor="order-date">Дата приказа</label></th>
                  <td>
                    <input
                      id="order-date"
                      type="date"
                      required={!willSaveDraft}
                      disabled={locked}
                      value={editing.date || ""}
                      onChange={(event) =>
                        setEditing({ ...editing, date: event.target.value || null })
                      }
                    />
                  </td>
                </tr>
                <tr>
                  <th scope="row"><label htmlFor="order-number">Номер приказа</label></th>
                  <td>
                    <input
                      id="order-number"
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
                  <th scope="row"><label htmlFor="order-title">Название</label></th>
                  <td>
                    <input
                      id="order-title"
                      required
                      maxLength={500}
                      disabled={locked}
                      value={editing.title}
                      onChange={(event) =>
                        setEditing({ ...editing, title: event.target.value })
                      }
                    />
                  </td>
                </tr>
                <tr>
                  <th scope="row"><label htmlFor="order-period">Проверяемый семестр</label></th>
                  <td>
                    <select
                      id="order-period"
                      required={!willSaveDraft}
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
                <tr>
                  <th scope="row"><label htmlFor="order-year">Учебный год</label></th>
                  <td>
                    <input id="order-year" readOnly value={editing.year} />
                  </td>
                </tr>
                <tr>
                  <th scope="row"><label htmlFor="order-semester">Семестр</label></th>
                  <td>
                    <input id="order-semester" readOnly value={editing.semester} />
                  </td>
                </tr>
                {detailFields.map(([key, label, type]) => detailRow(key, label, type))}
                <tr>
                  <th scope="row">
                    <label htmlFor="order-paper">Принимать бумажные отчёты</label>
                  </th>
                  <td>
                    <input
                      id="order-paper"
                      type="checkbox"
                      checked={paper}
                      disabled={isIssued}
                      onChange={(event) => {
                        const details: Order["details"] = {
                          ...editing.details,
                          paperReportsRequired: String(event.target.checked),
                        };
                        if (!event.target.checked) delete details.paperReportDeadline;
                        setEditing({ ...editing, details });
                      }}
                    />
                  </td>
                </tr>
                {paper && detailRow("paperReportDeadline", "Сдача бумажных отчётов до", "date")}
                {detailRow("checkSummaryDate", "Сводный отчёт по результатам проверки до", "date")}
              </tbody>
            </table>
            <div className="row-actions">
              {locked ? (
                <>
                  {isLpr && (
                    <Button
                      title="Редактировать"
                      color="btn-blue"
                      onClick={() => setConfirmPublishedEdit(true)}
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
                    title="Сохранить"
                    color="btn-blue"
                    disabled={action.busy || !editing.title}
                    onClick={() => action.run(save)}
                  />
                  {editing.id && editing.draft && (
                    <Button
                      title="Удалить черновик"
                      color="btn-red"
                      disabled={action.busy}
                      onClick={() => {
                        if (confirm("Удалить черновик?"))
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
            {confirmPublishedEdit && (
              <div className="notice" role="alert">
                <p>{publishedOrderWarning}</p>
                <div className="row-actions">
                  <Button
                    title="Продолжить изменение"
                    color="btn-red"
                    onClick={() => {
                      setConfirmPublishedEdit(false);
                      setEditingPublished(true);
                    }}
                  />
                  <Button
                    title="Отмена"
                    color="btn-blue"
                    onClick={() => setConfirmPublishedEdit(false)}
                  />
                </div>
              </div>
            )}
          </form>
        )}
      </Modal>
    </Page>
  );
}
