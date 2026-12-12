import { useState } from "react";

export function useAction() {
  const [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false),
    [failed, setFailed] = useState(false);
  async function run(work: () => Promise<unknown>) {
    setBusy(true);
    setNotice("");
    setFailed(false);
    try {
      await work();
      setNotice("Готово.");
    } catch (error) {
      setFailed(true);
      setNotice(
        error instanceof Error
          ? error.message
          : "Не удалось выполнить действие",
      );
    } finally {
      setBusy(false);
    }
  }
  return { notice, busy, failed, run };
}
