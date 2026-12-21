"use client";

import { useState } from "react";
import Page, { Notice } from "@/components/Page";
import Button from "@/components/button/Button";
import Modal from "@/components/modal/Modal";
import AssessmentImport from "@/components/pages/AssessmentImport";
import Table from "@/components/table/Table";
import { useList } from "@/lib/hooks";

type Target = {
  id: number;
  period: string;
  group: string;
  discipline: string;
  unavailable: string | null;
};

export default function AssessmentsPage() {
  const targets = useList<Target>("/results/assessment-imports");
  const [selected, setSelected] = useState<Target | null>(null);
  const [query, setQuery] = useState("");
  const filtered = targets.data.filter((row) =>
    `${row.group} ${row.discipline}`.toLowerCase().includes(query.trim().toLowerCase()),
  );
  return (
    <Page title="Импорт оценок">
      <Notice text={targets.error} error />
      <label className="native-field">
        Поиск по группе или дисциплине
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </label>
      {targets.loading ? (
        <p role="status">Загрузка проверок кафедры…</p>
      ) : !targets.error && (
        filtered.length ? (
          <Table
            data={filtered}
            columns={[
              { header: "Семестр", accessor: "period" },
              { header: "Группа", accessor: "group" },
              { header: "Дисциплина", accessor: "discipline" },
              {
                header: "Промежуточная аттестация",
                accessor: (row) => row.unavailable || (
                  <Button
                    title="Загрузить XLSX"
                    color="btn-blue"
                    onClick={() => setSelected(row)}
                  />
                ),
              },
            ]}
          />
        ) : (
          <p>{query ? "Совпадений нет." : "В открытых семестрах нет проверок вашей кафедры."}</p>
        )
      )}
      <Modal open={!!selected} onClose={() => setSelected(null)} title="Импорт оценок">
        {selected && (
          <AssessmentImport
            key={selected.id}
            testingId={selected.id}
            title={`${selected.group} — ${selected.discipline} · ${selected.period}`}
          />
        )}
      </Modal>
    </Page>
  );
}
