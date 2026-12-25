import { useEffect, useState } from "react";
import styles from "./Account.module.css";

type ResponseData = {
  message: string;
  code?: string;
  actions?: string[];
  options?: Record<string, [string, string]>;
};
const labels: Record<string, string> = {
  backup: "Выпустить резервный код",
  recover: "Восстановить аккаунт",
  export: "Скачать мои данные",
  delete: "Удалить аккаунт Scheduler",
  detach: "Отключить этот мессенджер",
  offer: "Подключить MAX",
  join: "Ввести код из Telegram",
  review: "Проверить объединение",
  cancel: "Отмена",
  confirm_detach: "Подтвердить отключение",
  confirm_delete: "Удалить безвозвратно",
  merge: "Объединить профили",
  restore: "Подтвердить восстановление",
};
const names: Record<string, string> = {
  role: "Активная роль",
  group: "Основная группа",
  teacher: "Преподаватель",
};
async function submit(
  token: string,
  action: string,
  code = "",
  choices: Record<string, boolean> = {},
) {
  const response = await fetch("/api/account/access", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token, action, code, choices }),
    credentials: "omit",
  });
  if (!response.ok)
    throw new Error("Ссылка или код недействительны. Проверьте ввод или откройте /account заново.");
  if (action === "export" || action.startsWith("download:")) {
    const url = URL.createObjectURL(await response.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = action.split(":")[2] ?? "scheduler.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    return;
  }
  return (await response.json()) as ResponseData;
}
export default function Account({ token }: { token: string }) {
  const [result, setResult] = useState<ResponseData>();
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState("");
  const [error, setError] = useState("");
  const [code, setCode] = useState("");
  const [choices, choose] = useState<Record<string, boolean>>({});
  useEffect(() => {
    void submit(token, "status")
      .then(setResult)
      .catch((e) => setError(String(e)));
  }, [token]);
  async function act(action: string) {
    if (["join", "recover", "backup"].includes(action) && !form) {
      setForm(action);
      setCode("");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const data = await submit(token, action, code, choices);
      if (data) {
        setResult(data);
        setForm("");
        setCode("");
        choose({});
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось выполнить действие");
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className={styles.page}>
      <span>Scheduler</span>
      <h1>Ваш аккаунт</h1>
      <p>{result?.message}</p>
      {result?.code && <code>{result.code}</code>}
      {Object.entries(result?.options ?? {}).map(([key, values]) => (
        <label key={key}>
          {names[key] || "Личная правка"}
          <select
            value={choices[key] ? "1" : "0"}
            onChange={(e) => choose({ ...choices, [key]: e.target.value === "1" })}
          >
            {values.map((v, i) => (
              <option key={i} value={i}>
                {v}
              </option>
            ))}
          </select>
        </label>
      ))}
      {form ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void act(form);
          }}
        >
          {form === "backup" ? (
            <p>Прежний код перестанет действовать. Новый код будет показан один раз.</p>
          ) : (
            <label>
              {form === "join" ? "Код связывания" : "Резервный код"}
              <input
                required
                type="password"
                autoComplete="off"
                maxLength={128}
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
            </label>
          )}
          <button disabled={busy}>Продолжить</button>
          <button type="button" onClick={() => setForm("")}>
            Назад
          </button>
        </form>
      ) : (
        result?.actions?.map((action) => (
          <button
            key={action}
            data-danger={action.includes("delete")}
            disabled={busy}
            onClick={() => void act(action)}
          >
            {labels[action] ?? `Скачать ${action.split(":")[2]}`}
          </button>
        ))
      )}
      {error && <p role="alert">{error}</p>}
    </main>
  );
}
