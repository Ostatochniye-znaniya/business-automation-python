"use client";

import { useState } from "react";
import { Download } from "lucide-react";
import MiniAlert from "@/components/alert/MiniAlert";
import Button from "@/components/button/Button";
import Dropzone from "@/components/dropzone/Dropzone";
import Modal from "@/components/modal/Modal";
import {
  importTestingHistory,
  testingHistoryTemplateUrl,
  type TestingHistoryImportResult,
} from "@/services/groupsTesting";
import styles from "./page.module.css";

export default function TestingHistoryImportModal({ onClose, onImported }: {
  onClose: () => void;
  onImported: (result: TestingHistoryImportResult) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const close = () => { if (!uploading) onClose(); };

  const selectFile = (selected: File) => {
    if (uploading) return;
    if (!selected.name.toLowerCase().endsWith(".xlsx") || selected.size === 0 || selected.size > 5 * 1024 * 1024) {
      setFile(null);
      setError("Выберите файл .xlsx размером до 5 МБ.");
      return;
    }
    setFile(selected);
    setError(null);
  };

  const upload = async () => {
    if (!file || uploading) return;
    setUploading(true);
    setError(null);
    try {
      onImported(await importTestingHistory(file));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Не удалось загрузить файл.");
      setUploading(false);
    }
  };

  return (
    <Modal open onClose={close} title="Загрузка предыдущих тестирований" footer={<>
      <Button color="btn-orange" title="Отмена" onClick={close} disabled={uploading} />
      <Button color="btn-blue" title={uploading ? "Загрузка…" : "Загрузить"} onClick={() => void upload()}
        disabled={!file || uploading} />
    </>}>
      <div className={styles.historyImport}>
        <p className="text">Укажите номер группы, год и семестр. Одна строка соответствует завершённому тестированию группы за семестр.</p>
        <Dropzone accept=".xlsx" onFile={selectFile} disabled={uploading}
          title={file?.name ?? "Перетащите файл сюда или нажмите, чтобы выбрать"}
          hint={file ? (uploading ? "Загружаем историю…" : "Нажмите, чтобы заменить файл") : "Excel (.xlsx), до 5 МБ"} />
        <a className={`btn btn-blue ${styles.historyTemplate}`} href={testingHistoryTemplateUrl} download>
          <Download size={17} aria-hidden="true" /> Скачать пример Excel
        </a>
        {error && <div role="alert"><MiniAlert type="error" text={error} /></div>}
      </div>
    </Modal>
  );
}
