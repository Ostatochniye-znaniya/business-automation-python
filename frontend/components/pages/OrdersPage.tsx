"use client";
import { useRef, useState } from "react";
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
const officials = [
  ["bossControl", "Начальник отдела контроля образовательного процесса"],
  ["bossMethod", "Начальник центра по учебно-методической работе"],
];
const publishedOrderWarning =
  "Изменения сохранятся в карточке приказа. Утверждённый PDF останется прежним. Продолжить?";

export default function OrdersPage() {
  const orders = useList<Order>("/orders"),
    periods = usePeriod(),
    action = useAction();
  const { userData } = useUser();
  const isLpr = userData?.role === "LPR";
  const [editing, setEditing] = useState<Order | null>(null),
    [search, setSearch] = useState(""),
    [editingPublished, setEditingPublished] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const isIssued = !!editing?.id && !editing.draft;
  const locked = isIssued && !editingPublished;
  const willSaveDraft =
    !isIssued && (!editing?.number?.trim() || !editing?.date);
  const selectedPeriod = periods.data.find(
    (row) => row.id === editing?.period_id,
  );
  const paper = locked
    ? editing?.details.paperReportsRequired === "true"
    : selectedPeriod?.paper_reports_required;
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
        <th scope="row">
          <label htmlFor={id}>{label}</label>
        </th>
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
                  required={!willSaveDraft}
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
  }

  async function save() {
    if (!editing || locked || action.busy || !form.current?.reportValidity())
      return;
    if (!willSaveDraft && !editing.number?.trim())
      throw new Error("Укажите номер приказа");
    if (
      !willSaveDraft &&
      !isIssued &&
      !confirm("Сформировать приказ? Утверждённый PDF нельзя будет изменить.")
    )
      return;
    const details = { ...editing.details };
    if (!paper) delete details.paperReportDeadline;
    await request(
      `/orders${editing.id ? `/${editing.id}` : ""}`,
      editing.id ? "PUT" : "POST",
      {
        ...editing,
        date: editing.date || null,
        draft: willSaveDraft,
        details,
      },
    );
    setEditing(null);
    setEditingPublished(false);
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
                row.date ? row.date.split("-").reverse().join(".") : "—",
            },
            {
              header: "",
              accessor: (row) => (
                <div className="row-actions">
                  <Button
                    title="Подробнее"
                    color="btn-blue"
                    onClick={() => openOrder(row)}
                  />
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
            <Notice
              text={action.failed ? action.notice : ""}
              error={action.failed}
            />
            {!isIssued && (
              <p className="notice">
                Если не указать номер приказа или дату, запись сохранится как
                черновик. Если указать оба значения, будет сформирован приказ.
              </p>
            )}
            <p className={styles.hint}>
              {paper
                ? "Требуются электронный и бумажный отчёты."
                : "Требуется только электронный отчёт."}{" "}
              Условия сдачи задаются для семестра.
            </p>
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
                      required={!willSaveDraft}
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
                      required={!willSaveDraft}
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
                        : willSaveDraft
                          ? "Сохранить черновик"
                          : "Сформировать приказ"
                    }
                    color="btn-blue"
                    disabled={
                      action.busy || !editing.title.trim() || !selectedPeriod
                    }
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
          </form>
        )}
      </Modal>
    </Page>
  );
}
