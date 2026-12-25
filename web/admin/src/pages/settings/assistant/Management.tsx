import { useState } from "react";
import { labels, roles, type Overview, type Act } from "./model";
import styles from "./Assistant.module.css";

const reasons: Record<string, string> = {
  uncertain: "Низкая уверенность",
  correction: "Исправление",
  unknown: "Не распознано",
  success: "Распознано",
};

export function Management({
  panel,
  data,
  busy,
  act,
}: {
  panel: string;
  data: Overview;
  busy: boolean;
  act: Act;
}) {
  const [kind, setKind] = useState("university");
  return (
    <>
      {panel === "examples" && data.examples && (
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
                <small>{reasons[item.reason] ?? item.reason}</small>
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
      {panel === "dictionary" && data.dictionary && (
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
          {!data.dictionary.length && <p>Добавьте первое сокращение для поиска по вузу или предмету.</p>}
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
      {panel === "admins" && data.admins && (
        <section>
          <h3>Разрешения администраторов</h3>
          <p>Включать помощника, менять параметры обучения и публиковать версии может только владелец.</p>
          {!data.admins.length && <p>Других администраторов пока нет.</p>}
          {data.admins.map(({ id, name, ...rights }) => (
            <article key={id}>
              <strong>{name}</strong>
              <div className={styles.row}>
                {(Object.keys(roles) as (keyof typeof roles)[]).map((k) => (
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
    </>
  );
}
