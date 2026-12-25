import { useState, useEffect } from "react";
import { request } from "../../../shared/api/client";
import styles from "./Assistant.module.css";

type Rights = { examples: boolean; stats: boolean; dictionary: boolean };
type Settings = { enabled: boolean; threshold: number; interval_days: number };
type Run = {
  id: string;
  status: string;
  reason: string;
  created_at: string;
  version?: string;
  invalidated: boolean;
  published_at?: string;
  active: boolean;
  metrics: Record<string, unknown>;
};
type Overview = {
  rights: Rights;
  configured: boolean;
  settings?: Settings[];
  runs?: Run[];
  admins?: (Rights & { name: string; id: string })[];
  examples?: { id: string; phrase: string; reason: string; labels?: { label: string } }[];
  dictionary?: { alias: string; value: string; kind: string; university_id?: string }[];
  universities?: { id: string; name: string }[];
};
const roles = { examples: "Проверка примеров", dictionary: "Словари", stats: "Статистика" };
const labels = {
  "schedule.day": "Расписание",
  "schedule.first": "Начало",
  "schedule.last": "Окончание",
  "schedule.span": "Длительность",
  "schedule.count": "Количество",
  "schedule.gaps": "Окна",
  "schedule.lunch": "Обед",
  "next_lesson.current": "Текущая пара",
  "next_lesson.next": "Следующая пара",
  unknown: "Вне темы",
};
const statuses: Record<string, string> = {
  queued: "В очереди",
  running: "Обучение",
  failed: "Проверки не пройдены",
  verified: "Готова к выпуску",
};
const load = () => request<Overview>("/api/ai/overview");
export function Assistant({ owner }: { owner: boolean }) {
  const [data, setData] = useState<Overview>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [sample, setSample] = useState("");
  const [kind, setKind] = useState("university");
  const [compare, setCompare] = useState("");
  useEffect(() => {
    void load()
      .then(setData)
      .catch(() => setNotice("Не удалось загрузить настройки Scheduler AI."));
  }, []);
  async function act(action: string, params: object = {}) {
    setBusy(true);
    setNotice("");
    try {
      if (action !== "refresh") {
        const response = await request<unknown>("/api/ai/manage", {
          method: "POST",
          body: JSON.stringify({ action, ...params }),
        });
        if (action === "compare") {
          setCompare(JSON.stringify(response, null, 2));
          return;
        }
      }
      setData(await load());
      setNotice("Обновлено");
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Не удалось сохранить");
      void load()
        .then(setData)
        .catch(() => setData(undefined));
    } finally {
      setBusy(false);
    }
  }
  const config = data?.settings?.[0];
  return (
    <div className={styles.main}>
      <section>
        <div className={styles.row}>
          <h2>Scheduler AI</h2>
          <button disabled={busy} onClick={() => void act("refresh")}>
            Обновить
          </button>
        </div>
        {notice && <p role="status">{notice}</p>}
        {data && !Object.values(data.rights).some(Boolean) && (
          <p>Для управления помощником нужны права владельца или индивидуальное разрешение.</p>
        )}
        {data && data.rights.stats && (
          <p>
            {data.configured ? "Подключение к локальному сервису настроено" : "Локальный сервис не настроен"}
          </p>
        )}
        {owner && config && (
          <form
            key={JSON.stringify(config)}
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              void act("settings", {
                enabled: f.has("enabled"),
                threshold: Number(f.get("threshold")),
                interval_days: Number(f.get("interval")),
              });
            }}
          >
            <label>
              <input type="checkbox" name="enabled" defaultChecked={config.enabled} /> Обрабатывать запросы
            </label>
            <label>
              Одобренных примеров до запуска
              <input type="number" min={1} name="threshold" defaultValue={config.threshold} required />
            </label>
            <label>
              Интервал в днях
              <input type="number" min={1} name="interval" defaultValue={config.interval_days} required />
            </label>
            <button disabled={busy}>Сохранить</button>
          </form>
        )}
      </section>
      {data?.runs && (
        <section>
          <div className={styles.row}>
            <h3>Версии модели</h3>
            {owner && (
              <button disabled={busy} onClick={() => void act("train")}>
                Запланировать обучение
              </button>
            )}
          </div>
          <p>
            Допуск к выпуску требует 95% точных простых запросов, 90% комбинированных, 95% поиска в тройке и
            нуля критических ошибок.
          </p>
          {owner && (
            <input
              placeholder="Тестовая фраза для сравнения"
              value={sample}
              onChange={(e) => setSample(e.target.value)}
            />
          )}
          {compare && <pre>{compare}</pre>}
          {!data.runs.length && <p>Обучений пока нет.</p>}
          {data.runs.map((run) => (
            <article key={run.id}>
              <strong>
                {run.active
                  ? "Активна"
                  : run.invalidated
                    ? "Выпуск заблокирован"
                    : statuses[run.status] || run.status}{" "}
                · {run.version?.slice(0, 10) || run.id.slice(0, 8)}
              </strong>
              <p>
                {new Date(run.created_at).toLocaleString("ru-RU")} · {run.reason}
              </p>
              <details>
                <summary>Показатели и проверка версии</summary>
                <pre>{JSON.stringify(run.metrics, null, 2)}</pre>
              </details>
              {owner && run.version && !run.invalidated && (
                <div className={styles.row}>
                  <button
                    disabled={busy || !sample.trim()}
                    onClick={() => void act("compare", { id: run.id, value: sample })}
                  >
                    Сравнить разбор
                  </button>
                  {run.status === "verified" && !run.active && (
                    <button
                      disabled={busy}
                      onClick={() => void act(run.published_at ? "rollback" : "publish", { id: run.id })}
                    >
                      {run.published_at ? "Откатить к версии" : "Опубликовать"}
                    </button>
                  )}
                </div>
              )}
            </article>
          ))}
        </section>
      )}
      {data?.examples && (
        <section>
          <h3>Проверка примеров</h3>
          {!data.examples.length && <p>Пока нет обезличенных примеров.</p>}
          {data.examples.map((item) => (
            <form
              key={item.id}
              onSubmit={(e) => {
                e.preventDefault();
                void act("approve", {
                  id: item.id,
                  value: new FormData(e.currentTarget).get("label"),
                });
              }}
            >
              <label>
                {item.phrase}
                <small>{item.reason}</small>
                <select
                  name="label"
                  disabled={!!item.labels}
                  defaultValue={item.labels?.label || ""}
                  required
                >
                  <option value="">Выберите смысл запроса</option>
                  {Object.entries(labels).map(([v, name]) => (
                    <option key={v} value={v}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
              {!item.labels && <button disabled={busy}>Одобрить</button>}
              <button disabled={busy} type="button" onClick={() => void act("reject", { id: item.id })}>
                {item.labels ? "Исключить" : "Отклонить"}
              </button>
            </form>
          ))}
        </section>
      )}
      {data?.dictionary && (
        <section>
          <h3>Словари</h3>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void act("alias", Object.fromEntries(new FormData(e.currentTarget)));
            }}
          >
            <select
              name="kind"
              aria-label="Тип сокращения"
              value={kind}
              onChange={(e) => setKind(e.target.value)}
            >
              <option value="university">Вуз</option>
              <option value="subject">Дисциплина</option>
            </select>
            {kind === "subject" && (
              <select name="university_id" aria-label="Вуз дисциплины">
                <option value="">Все вузы</option>
                {data.universities?.map(({ id, name }) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </select>
            )}
            <input
              required
              name="id"
              maxLength={100}
              aria-label="Сокращение"
              placeholder={kind === "subject" ? "Например, матан" : "Сокращение вуза"}
            />
            <input
              required
              name="value"
              maxLength={512}
              aria-label="Полное название"
              placeholder={kind === "subject" ? "Название из расписания" : "Полное название"}
            />
            <button disabled={busy}>Сохранить</button>
          </form>
          {data.dictionary.map((row) => (
            <div key={JSON.stringify([row.university_id, row.alias])} className={styles.row}>
              <span className={styles.mapping}>
                {row.alias} → {row.value}
                <small>
                  {row.kind === "university"
                    ? "Вуз"
                    : row.university_id
                      ? (data.universities?.find((u) => u.id === row.university_id)?.name ??
                        row.university_id)
                      : "Все вузы"}
                </small>
              </span>
              <button
                disabled={busy}
                onClick={() => void act("remove_alias", { id: row.alias, university_id: row.university_id })}
              >
                Удалить
              </button>
            </div>
          ))}
        </section>
      )}
      {owner && data?.admins && (
        <section>
          <h3>Разрешения администраторов</h3>
          {data.admins.map(({ id, name, ...rights }) => (
            <article key={id}>
              <strong>{name}</strong>
              <div className={styles.row}>
                {(Object.keys(roles) as (keyof Rights)[]).map((k) => (
                  <label key={k}>
                    <input
                      type="checkbox"
                      checked={rights[k]}
                      disabled={busy}
                      onChange={(e) =>
                        void act("permissions", {
                          id,
                          rights: { ...rights, [k]: e.target.checked },
                        })
                      }
                    />
                    {roles[k]}
                  </label>
                ))}
              </div>
            </article>
          ))}
        </section>
      )}
    </div>
  );
}
