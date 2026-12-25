import { useState } from "react";
import type { Overview, Act } from "./model";
import styles from "./Assistant.module.css";

const statuses: Record<string, string> = {
  queued: "В очереди",
  running: "Обучение",
  failed: "Проверки не пройдены",
  verified: "Готова к выпуску",
};
const reasons: Record<string, string> = {
  initial: "Модель релиза",
  manual: "Ручной запуск",
  schedule: "По расписанию",
  examples: "Новые примеры",
};
function percentage(value: unknown) {
  return typeof value === "number"
    ? (value * 100).toLocaleString("ru-RU", { maximumFractionDigits: 1 }) + "%"
    : "—";
}

export function Versions({
  data,
  busy,
  owner,
  act,
  comparison,
  clear,
}: {
  data: Overview;
  busy: boolean;
  owner: boolean;
  act: Act;
  comparison: string;
  clear: () => void;
}) {
  const [sample, setSample] = useState("");
  return (
    <section>
      <h3>Версии модели</h3>
      <p>
        Для публикации требуется от 95% точных простых запросов, 90% составных, 95% попаданий в тройку и ноль
        критических ошибок.
      </p>
      {owner && data.loaded_version && (
        <input
          aria-label="Тестовая фраза"
          maxLength={1024}
          placeholder="Тестовая фраза для сравнения"
          value={sample}
          onChange={(e) => {
            setSample(e.target.value);
            clear();
          }}
        />
      )}
      {comparison && <pre>{comparison}</pre>}
      {!data.runs?.length && <p>Обучений пока нет.</p>}
      {data.runs?.map((run) => {
        const metrics = run.metrics;
        const status = run.active
          ? "Активна"
          : run.published_at
            ? "Опубликована ранее"
            : (statuses[run.status] ?? run.status);
        return (
          <article key={run.id}>
            <div className={styles.row}>
              <strong>
                {status} · {run.version?.slice(0, 10) || run.id.slice(0, 8)}
              </strong>
              <small>
                {new Date(run.created_at).toLocaleString("ru-RU")} · {reasons[run.reason] ?? run.reason}
              </small>
            </div>
            {run.invalidated && (
              <p className={styles.warning}>Повторная публикация заблокирована после удаления примеров.</p>
            )}
            {typeof metrics.simple === "number" && (
              <div className={styles.metrics}>
                <div>
                  <small>Простые</small>
                  {percentage(metrics.simple)}
                </div>
                <div>
                  <small>Составные</small>
                  {percentage(metrics.combined)}
                </div>
                <div>
                  <small>В тройке</small>
                  {percentage(metrics.top3)}
                </div>
                <div>
                  <small>Критические ошибки</small>
                  {String(metrics.critical ?? "—")}
                </div>
              </div>
            )}
            {Object.keys(metrics).length > 0 && (
              <details>
                <summary>Все показатели</summary>
                <pre>{JSON.stringify(metrics, null, 2)}</pre>
              </details>
            )}
            {owner && run.version && !run.invalidated && !run.active && (
              <div className={styles.actions}>
                {data.loaded_version && (
                  <button
                    disabled={busy || !sample.trim()}
                    onClick={() => void act("compare", { id: run.id, value: sample.trim() })}
                  >
                    Сравнить разбор
                  </button>
                )}
                {run.status === "verified" && (
                  <button
                    disabled={busy}
                    onClick={() => {
                      const label = run.published_at ? "Вернуться к версии" : "Опубликовать версию";
                      if (window.confirm(label + " " + run.version?.slice(0, 10) + " для всех каналов?"))
                        void act(run.published_at ? "rollback" : "publish", { id: run.id });
                    }}
                  >
                    {run.published_at ? "Откатить к версии" : "Опубликовать"}
                  </button>
                )}
              </div>
            )}
          </article>
        );
      })}
    </section>
  );
}
