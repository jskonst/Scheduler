import { formatDateTime } from "../../shared/lib/format";
import { classNames } from "../../../../shared/classNames";
import layoutStyles from "../../ui/layout/Layout.module.css";
import styles from "./UsersPage.module.css";
import stateStyles from "../../ui/state/State.module.css";
import buttonStyles from "../../ui/button/Button.module.css";
import { useViewState } from "../../shared/hooks/useViewState";
import { useState } from "react";
import { Shield } from "lucide-react";
import { api } from "../../shared/api";
import { EmptyBlock, ErrorBlock, LoadingBlock, SearchField, type ToastMessage } from "../../ui";
import { useDebounced, useRemote } from "../../shared/hooks";
import type { AdminIdentity, AdminRole, UserRestrictions } from "../../shared/model";

const roleLabels: Record<AdminRole, string> = {
  none: "Нет доступа",
  read_only: "Только просмотр",
  support: "Поддержка",
  editor: "Редактор",
  reviewer: "Проверяющий",
  operator: "Оператор",
  owner: "Владелец",
};

export function UsersPage({
  user,
  notify,
}: {
  user: AdminIdentity;
  notify: (text: string, tone?: ToastMessage["tone"]) => void;
}) {
  const [query, setQuery] = useViewState("users:query", "");
  const [busy, setBusy] = useState<Set<string>>(() => new Set());
  const markBusy = (id: string, value: boolean) =>
    setBusy((current) => {
      const next = new Set(current);
      if (value) next.add(id);
      else next.delete(id);
      return next;
    });
  const debounced = useDebounced(query);
  const users = useRemote(() => api.users(debounced), [debounced]);

  const [filter, setFilter] = useState("all");
  const visibleUsers = users.data?.filter(item =>
    filter === "all" || (filter === "admin" ? item.is_admin : (item.role ?? "student") === filter),
  );

  const changeRole = async (id: string, role: AdminRole) => {
    markBusy(id, true);
    try {
      await api.updateUser(id, role);
      notify(`Назначена роль: ${roleLabels[role]}`);
      await users.reload();
    } catch (caught) {
      notify(
        caught instanceof Error ? caught.message : "Не удалось изменить роль",
        "error",
      );
    } finally {
      markBusy(id, false);
    }
  };

  const changeRestriction = async (
    id: string,
    field: keyof UserRestrictions,
    value: boolean,
  ) => {
    markBusy(id, true);
    try {
      const result = await api.updateUserRestrictions(id, { [field]: value });
      users.setData(
        (current) =>
          current?.map((item) =>
            item.id === id ? { ...item, ...result } : item,
          ) ?? null,
      );
      notify(
        field === "bot_blocked"
          ? result.bot_blocked
            ? "Бот заблокирован для пользователя"
            : "Бот снова доступен пользователю"
          : result.support_blocked
            ? "Новые обращения запрещены"
            : "Новые обращения разрешены",
      );
    } catch (caught) {
      notify(
        caught instanceof Error
          ? caught.message
          : "Не удалось изменить ограничение",
        "error",
      );
    } finally {
      markBusy(id, false);
    }
  };

  return (
    <div className={classNames(layoutStyles["page-stack"], styles["users-page"])}>
      <div className={classNames(layoutStyles["page-intro"], layoutStyles["compact-intro"])}>
        <div>
          <h2>Пользователи и права</h2>
          <p>Права доступа и ограничения применяются сразу.</p>
          <details className={styles.help}>
            <summary>Как работают ограничения</summary>
            Для входа в админку нужна подтверждённая учётная запись Telegram. Блокировка бота отключает ответы и уведомления. Запрет обращений закрывает только горячую линию.
          </details>
        </div>
        <SearchField
          value={query}
          onChange={setQuery}
          placeholder="ID или username"
        />
      </div>
      <section aria-label="Пользователи">
        <div className={styles.filters} role="group" aria-label="Фильтр пользователей">
          {Object.entries({all: "Все", student: "Студенты", teacher: "Преподаватели", admin: "Администраторы"}).map(([id, title]) =>
            <button type="button" key={id} aria-pressed={id === filter} onClick={() => setFilter(id)}>{title}</button>)}
        </div>
        {users.data?.length === 200 && <p className={styles.limit}>Фильтр применяется к первым 200 результатам. Уточните ID или имя пользователя, чтобы сузить поиск.</p>}
        {users.loading && !users.data ? (
          <LoadingBlock rows={6} />
        ) : users.error ? (
          <ErrorBlock message={users.error} retry={users.reload} />
        ) : !visibleUsers?.length ? (
          <EmptyBlock
            title="Пользователей нет"
            text={query || filter !== "all" ? "Измените запрос или выберите другой фильтр." : "Они появятся после первого запуска бота."}
          />
        ) : (
          <div className={styles["user-grid"]}>
            {visibleUsers.map((item) => (
              <article
                className={styles["user-card"]}
                key={item.id}
                aria-label={`Пользователь ${item.username || item.id}`}
              >
                <div
                  className={classNames(styles["user-avatar"], item.is_admin ? stateStyles["is-admin"] : undefined)}
                >
                  {(item.username || item.id).slice(0, 1).toUpperCase()}
                </div>
                <div className={styles["user-copy"]}>
                  <div>
                    <h3>
                      {item.username
                        ? `@${item.username.replace("@", "")}`
                        : `ID ${item.id}`}
                    </h3>
                    {item.is_admin && (
                      <span className={styles["admin-label"]}>
                        <Shield size={12} /> admin
                      </span>
                    )}
                  </div>
                  <p>Telegram ID: {item.id}</p>
                  <dl className={styles["user-details"]}>
                    <div>
                      <dt>Расписание</dt>
                      <dd>
                        {item.role === "teacher"
                          ? `Преподаватель · ${item.teacher_name || "не выбран"}${item.teacher_university_name ? ` · ${item.teacher_university_name}` : ""}`
                          : `Студент · ${item.default_group_name || "группа не выбрана"}${item.default_group_university_name ? ` · ${item.default_group_university_name}` : ""}`}
                      </dd>
                    </div>
                    <div>
                      <dt>Подписки на группы</dt>
                      <dd>{item.subscriptions}</dd>
                    </div>
                    <div>
                      <dt>Обновления сервиса</dt>
                      <dd>
                        {item.service_updates_consent == null
                          ? "Ответа нет"
                          : item.service_updates_consent
                            ? "Согласие получено"
                            : "Отказ"}
                      </dd>
                    </div>
                    <div>
                      <dt>Ежедневное расписание</dt>
                      <dd>
                        {item.daily_enabled
                          ? [item.daily_time, item.schedule_timezone].filter(Boolean).join(" · ")
                          : "Выключено"}
                      </dd>
                    </div>
                    <div>
                      <dt>Уведомления</dt>
                      <dd>
                        {item.notifications_enabled ? "Включены" : "Выключены"}
                      </dd>
                    </div>
                    <div>
                      <dt>Дата регистрации</dt>
                      <dd>{formatDateTime(item.created_at)}</dd>
                    </div>
                  </dl>
                </div>
                <div className={styles["user-actions"]}>
                  <label className={styles["role-select"]}>
                    <Shield size={15} />
                    <select
                      aria-label="Административная роль"
                      value={item.admin_role}
                      disabled={busy.has(item.id) || item.id === user.id}
                      onChange={(event) =>
                        void changeRole(
                          item.id,
                          event.target.value as AdminRole,
                        )
                      }
                    >
                      {Object.entries(roleLabels).map(([role, label]) => (
                        <option key={role} value={role}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className={styles["user-restrictions"]}>
                    <span
                      className={item.bot_blocked ? classNames(styles["restriction-status"], stateStyles["is-blocked"]) : styles["restriction-status"]}
                    >
                      Бот: {item.bot_blocked ? "заблокирован" : "доступен"}
                    </span>
                    <button
                      type="button"
                      className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
                      disabled={busy.has(item.id)}
                      onClick={() =>
                        void changeRestriction(
                          item.id,
                          "bot_blocked",
                          !item.bot_blocked,
                        )
                      }
                    >
                      {item.bot_blocked
                        ? "Разблокировать бота"
                        : "Заблокировать бота"}
                    </button>
                    <span
                      className={item.support_blocked ? classNames(styles["restriction-status"], stateStyles["is-blocked"]) : styles["restriction-status"]}
                    >
                      Обращения:{" "}
                      {item.support_blocked ? "запрещены" : "разрешены"}
                    </span>
                    <button
                      type="button"
                      className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
                      disabled={busy.has(item.id)}
                      onClick={() =>
                        void changeRestriction(
                          item.id,
                          "support_blocked",
                          !item.support_blocked,
                        )
                      }
                    >
                      {item.support_blocked
                        ? "Разрешить обращения"
                        : "Запретить обращения"}
                    </button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
