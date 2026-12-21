import { formatDateTime, formatDuration, intervalLabel, number, relativeTime } from "../../shared/lib/format";
import { classNames } from "../../../../shared/classNames";
import layoutStyles from "../../ui/layout/Layout.module.css";
import styles from "./SourcesPage.module.css";
import buttonStyles from "../../ui/button/Button.module.css";
import tabsStyles from "../../ui/tabs/Tabs.module.css";
import stateStyles from "../../ui/state/State.module.css";
import progressStyles from "../../ui/progress/Progress.module.css";
import dialogStyles from "../../ui/dialog/Dialog.module.css";
import { useViewState } from "../../shared/hooks/useViewState";
import { useState } from "react";
import {
  ArchiveRestore,
  ArrowRight,
  Check,
  Eye,
  ExternalLink,
  Info,
  PlugZap,
  Power,
  PowerOff,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Trash2,
  Users,
  X,
} from "lucide-react";
import { api } from "../../shared/api";
import { DialogPortal, EmptyBlock, ErrorBlock, LoadingBlock, SourceGlyph, StatusPill, type ToastMessage } from "../../ui";
import { SnapshotReviewDialog } from "../../features/snapshot-review/SnapshotReviewDialog";
import { useRemote } from "../../shared/hooks";
import type {
  GroupIdentityConflict,
  ParserSnapshot,
  SourceView,
} from "../../shared/model";

const adapterLabels: Record<string, string> = {
  isuct: "ISUCT",
  ispu: "ISPU",
  external_push: "Внешний коннектор",
  "managed:ivgpu": "Управляемый парсер",
  declarative_snapshot: "JSON по HTTPS",
};

export function SourcesPage({
  canOperate = false,
  notify,
}: {
  notify: (text: string, tone?: ToastMessage["tone"]) => void;
  canOperate?: boolean;
}) {
  const {
    data,
    loading,
    error,
    reload: reloadSources,
  } = useRemote(api.sources, []);
  const {
    data: snapshots,
    loading: snapshotsLoading,
    error: snapshotsError,
    reload: reloadSnapshots,
  } = useRemote(() => api.parserSnapshots("", ""), []);
  const [busy, setBusy] = useState("");
  const [intervalDrafts, setIntervalDrafts] = useState<Record<string, string>>(
    {},
  );
  const [reviewing, setReviewing] = useState<{
    snapshot: ParserSnapshot;
    sourceName: string;
    approvalOnly: boolean;
  } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<SourceView | null>(null);
  const [identityResolution, setIdentityResolution] = useState<{
    source: SourceView;
    conflict: GroupIdentityConflict;
    resolution: "rename" | "new_group";
  } | null>(null);
  const [listView, setListView] = useViewState<"active" | "archived">(
    "SourcesPage:listView",
    "active",
  );

  const allSources = data ?? [];
  const activeSources = allSources.filter(
    (source) => source.lifecycle_status !== "archived",
  );
  const archivedSources = allSources.filter(
    (source) => source.lifecycle_status === "archived",
  );
  const visibleSources =
    listView === "archived" ? archivedSources : activeSources;

  async function reload() {
    await Promise.all([reloadSources(), reloadSnapshots()]);
  }

  async function sync(id: string) {
    setBusy(id);
    try {
      await api.syncSource(id);
      notify("Обновление запущено");
      window.setTimeout(() => void reload(), 800);
    } catch (caught) {
      notify(
        caught instanceof Error
          ? caught.message
          : "Не удалось запустить обновление",
        "error",
      );
    } finally {
      setBusy("");
    }
  }

  async function updateInterval(id: string, seconds: number) {
    setBusy(id);
    try {
      await api.updateSource(id, { update_interval: seconds });
      notify(`Интервал изменён: ${intervalLabel(seconds)}`);
      await reload();
    } catch (caught) {
      notify(
        caught instanceof Error
          ? caught.message
          : "Не удалось изменить интервал",
        "error",
      );
    } finally {
      setBusy("");
    }
  }

  async function toggleSource(source: SourceView) {
    const nextState = !source.is_enabled;
    setBusy(source.id);
    try {
      await api.updateSource(source.id, { is_enabled: nextState });
      notify(
        nextState
          ? "Источник включён и будет обновлён ближайшим проходом воркера"
          : "Источник отключён. Опубликованное расписание сохранено",
      );
      await reload();
    } catch (caught) {
      notify(
        caught instanceof Error
          ? caught.message
          : "Не удалось изменить состояние источника",
        "error",
      );
    } finally {
      setBusy("");
    }
  }

  async function removeSource(source: SourceView) {
    setBusy(source.id);
    try {
      await api.deleteSource(source.id);
      setDeleteTarget(null);
      notify(`Источник ${source.university_name} перенесён в архив`);
      await reload();
    } catch (caught) {
      notify(
        caught instanceof Error
          ? caught.message
          : "Не удалось архивировать источник",
        "error",
      );
    } finally {
      setBusy("");
    }
  }

  async function restoreSource(source: SourceView) {
    setBusy(source.id);
    try {
      await api.restoreSource(source.id);
      notify(
        `${source.university_name} возвращён из архива. Перед автоматическим обновлением проверьте настройки и включите источник.`,
      );
      await reload();
    } catch (caught) {
      notify(
        caught instanceof Error
          ? caught.message
          : "Не удалось восстановить источник",
        "error",
      );
    } finally {
      setBusy("");
    }
  }

  async function publishSnapshot(id: string) {
    const snapshot = snapshots?.find((item) => item.id === id);
    const source = data?.find((item) => item.id === snapshot?.data_source_id);
    const approvalOnly = source?.lifecycle_status !== "active";
    if (
      !window.confirm(
        approvalOnly
          ? "Одобрить снимок для последующей активации источника? Боевое расписание пока не изменится."
          : "Опубликовать этот снимок несмотря на обнаруженные отклонения?",
      )
    ) {
      return false;
    }
    setBusy(id);
    try {
      await api.publishParserSnapshot(
        id,
        "Отклонения проверены администратором",
      );
      notify(
        approvalOnly
          ? "Снимок одобрен. Он будет применён атомарно при активации источника"
          : "Снимок опубликован",
      );
      await reload();
      return true;
    } catch (caught) {
      notify(
        caught instanceof Error
          ? caught.message
          : approvalOnly
            ? "Не удалось одобрить снимок"
            : "Не удалось опубликовать снимок",
        "error",
      );
      return false;
    } finally {
      setBusy("");
    }
  }

  async function rejectSnapshot(id: string) {
    const reason = window.prompt("Почему снимок отклонён?");
    if (!reason?.trim()) return false;
    setBusy(id);
    try {
      await api.rejectParserSnapshot(id, reason.trim());
      notify("Снимок отклонён, рабочие данные не изменены");
      await reload();
      return true;
    } catch (caught) {
      notify(
        caught instanceof Error
          ? caught.message
          : "Не удалось отклонить снимок",
        "error",
      );
      return false;
    } finally {
      setBusy("");
    }
  }

  async function rollback(id: string) {
    if (
      !window.confirm(
        "Восстановить предыдущий опубликованный снимок? Подписчики получат уведомления о фактических изменениях.",
      )
    ) {
      return;
    }
    setBusy(id);
    try {
      await api.rollbackSource(id);
      notify("Предыдущий снимок восстановлен");
      await reload();
    } catch (caught) {
      notify(
        caught instanceof Error ? caught.message : "Не удалось выполнить откат",
        "error",
      );
    } finally {
      setBusy("");
    }
  }

  async function resolveIdentityConflict() {
    if (!identityResolution) return;
    const { source, conflict, resolution } = identityResolution;
    setBusy(conflict.id);
    let resolved = false;
    try {
      await api.resolveGroupIdentityConflict(
        source.id,
        conflict.id,
        resolution,
      );
      resolved = true;
      setIdentityResolution(null);
      try {
        await api.syncSource(source.id);
      } catch (syncError) {
        notify(
          `Решение сохранено, но обновление не запустилось: ${
            syncError instanceof Error
              ? syncError.message
              : "неизвестная ошибка"
          }. Запустите источник вручную.`,
          "error",
        );
        await reload();
        return;
      }
      notify(
        resolution === "rename"
          ? `Группа переименована в ${conflict.incoming_name}. Обновление источника запущено`
          : `Для ${conflict.incoming_name} создана отдельная группа. Обновление источника запущено`,
      );
      window.setTimeout(() => void reload(), 900);
    } catch (caught) {
      if (resolved) return;
      notify(
        caught instanceof Error
          ? caught.message
          : "Не удалось разрешить конфликт группы",
        "error",
      );
    } finally {
      setBusy("");
    }
  }

  async function commitInterval(id: string, currentSeconds: number) {
    const draft = intervalDrafts[id];
    if (draft === undefined) return;

    const minutes = Number(draft);
    if (!Number.isInteger(minutes) || minutes < 5 || minutes > 10_080) {
      notify("Интервал должен быть целым числом от 5 до 10 080 минут", "error");
      setIntervalDrafts((current) => {
        const next = { ...current };
        delete next[id];
        return next;
      });
      return;
    }

    setIntervalDrafts((current) => {
      const next = { ...current };
      delete next[id];
      return next;
    });
    const seconds = minutes * 60;
    if (seconds !== currentSeconds) await updateInterval(id, seconds);
  }

  if (loading && !data) return <LoadingBlock rows={5} />;
  if (error && !data) return <ErrorBlock message={error} retry={reload} />;

  return (
    <div className={classNames(layoutStyles["page-stack"], styles["sources-page"])}>
      <div className={layoutStyles["page-intro"]}>
        <div>
          <h2>Подключённые источники</h2>
          <p>Интервал задаёт частоту полной синхронизации каждого сайта.</p>
        </div>
        <button className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])} onClick={() => void reload()}>
          <RefreshCw size={16} /> Обновить список
        </button>
      </div>

      {error && <ErrorBlock message={error} retry={reloadSources} />}
      {snapshotsLoading && !snapshots && (
        <p role="status">Снимки расписания загружаются…</p>
      )}
      {snapshotsError && (
        <ErrorBlock
          message={`Снимки расписания: ${snapshotsError}`}
          retry={reloadSnapshots}
        />
      )}

      <nav className={tabsStyles["lifecycle-tabs"]} aria-label="Состояние источников">
        <button
          className={listView === "active" ? stateStyles["is-active"] : undefined}
          type="button"
          onClick={() => setListView("active")}
        >
          Рабочие <span>{activeSources.length}</span>
        </button>
        <button
          className={listView === "archived" ? stateStyles["is-active"] : undefined}
          type="button"
          onClick={() => setListView("archived")}
        >
          Архив <span>{archivedSources.length}</span>
        </button>
      </nav>

      <section className={styles["source-list"]}>
        {!visibleSources.length && (
          <EmptyBlock
            title={
              listView === "archived" ? "Архив пуст" : "Рабочих источников нет"
            }
            text={
              listView === "archived"
                ? "Архивированные источники появятся здесь и их можно будет восстановить."
                : "Подключите источник или восстановите ранее архивированный."
            }
          />
        )}
        {visibleSources.map((source) => {
          const archived = source.lifecycle_status === "archived";
          const externalConnector = source.adapter_type === "external_push";
          const reviewable =
            snapshots?.filter(
              (snapshot) =>
                snapshot.data_source_id === source.id &&
                (snapshot.status === "quarantined" ||
                  snapshot.status === "staged"),
            ) ?? [];
          const isBusy = busy === source.id || source.running;
          const duration =
            source.latest_finished_at && source.latest_started_at
              ? formatDuration(
                  new Date(source.latest_finished_at).getTime() -
                    new Date(source.latest_started_at).getTime(),
                )
              : "—";
          return (
            <article
              className={classNames(styles["source-row"], layoutStyles["card-surface"], source.is_enabled ? undefined : stateStyles["is-disabled"], source.running ? stateStyles["is-running"] : undefined, archived ? stateStyles["is-archived"] : undefined)}
              key={source.id}
            >
              <div className={styles["source-identity"]}>
                <SourceGlyph name={source.university_name} />
                <div>
                  <div className={styles.identityTitle}><h3>{source.university_name}</h3> {!archived && <StatusPill health={source.health} />}</div>
                  <p>{source.university_full_name}</p>
                  {source.insecure_transport && (
                    <span className={styles["source-transport-warning"]}>
                      <Info size={13} /> Официальный сайт использует HTTP
                    </span>
                  )}
                  <span className={styles["source-adapter-label"]}>
                    {adapterLabels[source.adapter_type] ?? source.adapter_type}
                  </span>
                </div>
              </div>

              <div className={styles["source-row-stats"]}>
                <div>
                  <span>
                    {!source.is_enabled
                      ? "Автообновление"
                      : source.last_error
                        ? "Следующая попытка"
                        : "Последний запуск"}
                  </span>
                  <strong>
                    {!source.is_enabled
                      ? "Отключено"
                      : formatDateTime(
                          source.last_error
                            ? source.next_retry_at
                            : source.last_run_at,
                        )}
                  </strong>
                  <em>
                    {!source.is_enabled
                      ? "Данные в базе сохранены"
                      : source.last_error
                        ? `${number.format(source.consecutive_failures)} ошибок подряд`
                        : relativeTime(source.last_run_at)}
                  </em>
                </div>
                <div>
                  <span>Последняя публикация</span>
                  <strong>
                    {source.last_published_at
                      ? formatDateTime(source.last_published_at)
                      : "Ещё не опубликовано"}
                  </strong>
                  <em>Последняя попытка: {duration}</em>
                </div>
                <div>
                  <span>В базе</span>
                  <strong>{number.format(source.lesson_count)} занятий</strong>
                  <em>{number.format(source.group_count)} групп</em>
                </div>
              </div>

              <div className={styles["source-row-actions"]}>
                {archived ? (
                  <>
                    <span className={styles["source-archive-status"]}>
                      Архивирован {formatDateTime(source.archived_at)}
                    </span>
                    <button
                      className={classNames(buttonStyles["button"], buttonStyles["button-primary"])}
                      disabled={!canOperate || busy === source.id}
                      onClick={() => void restoreSource(source)}
                    >
                      <ArchiveRestore size={15} /> Восстановить
                    </button>
                  </>
                ) : (
                  <>
                    {externalConnector ? (
                      <>
                        <div className={styles["source-external-control"]}>
                          <span>Обновление</span>
                          <strong>Управляется внешним коннектором</strong>
                        </div>
                        <button
                          className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
                          disabled={
                            !canOperate || isBusy || !source.current_snapshot_id
                          }
                          onClick={() => void rollback(source.id)}
                        >
                          <RotateCcw size={15} /> Откатить снимок
                        </button>
                        <button
                          className={classNames(buttonStyles["button"], buttonStyles["button-primary"])}
                          disabled={!canOperate}
                          onClick={() => {
                            window.location.hash = "/connectors";
                          }}
                        >
                          <PlugZap size={15} /> Открыть коннектор
                        </button>
                      </>
                    ) : (
                      <>
                        <label>
                          <span>Интервал, мин</span>
                          <input
                            type="number"
                            min={5}
                            max={10_080}
                            step={1}
                            inputMode="numeric"
                            value={
                              intervalDrafts[source.id] ??
                              String(source.update_interval / 60)
                            }
                            disabled={!canOperate || busy === source.id}
                            aria-label={`Интервал обновления ${source.university_name} в минутах`}
                            onChange={(event) =>
                              setIntervalDrafts((current) => ({
                                ...current,
                                [source.id]: event.target.value,
                              }))
                            }
                            onBlur={() =>
                              void commitInterval(
                                source.id,
                                source.update_interval,
                              )
                            }
                            onKeyDown={(event) => {
                              if (event.key === "Enter")
                                event.currentTarget.blur();
                              if (event.key === "Escape") {
                                setIntervalDrafts((current) => {
                                  const next = { ...current };
                                  delete next[source.id];
                                  return next;
                                });
                                event.currentTarget.blur();
                              }
                            }}
                          />
                        </label>
                        <button
                          className={classNames(buttonStyles["button"], buttonStyles["button-primary"])}
                          disabled={!canOperate || isBusy || !source.is_enabled}
                          onClick={() => void sync(source.id)}
                        >
                          <RefreshCw
                            size={16}
                            className={isBusy ? progressStyles["spin"] : undefined}
                          />{" "}
                          {source.running ? "Обновляется" : "Запустить"}
                        </button>
                        <button
                          className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
                          disabled={
                            !canOperate || isBusy || !source.current_snapshot_id
                          }
                          onClick={() => void rollback(source.id)}
                        >
                          <RotateCcw size={15} /> Откатить
                        </button>
                        <button
                          className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
                          disabled={!canOperate || isBusy}
                          onClick={() => void toggleSource(source)}
                        >
                          {source.is_enabled ? (
                            <>
                              <PowerOff size={15} /> Отключить
                            </>
                          ) : (
                            <>
                              <Power size={15} /> Включить
                            </>
                          )}
                        </button>
                        <button
                          className={classNames(buttonStyles["button"], buttonStyles["button-danger-soft"])}
                          disabled={!canOperate || isBusy}
                          onClick={() => setDeleteTarget(source)}
                        >
                          <Trash2 size={15} /> В архив
                        </button>
                      </>
                    )}
                  </>
                )}
                {source.schedule_url && (
                  <a
                    href={source.schedule_url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Сайт расписания <ExternalLink size={13} />
                  </a>
                )}
              </div>

              {!archived &&
                (source.identity_conflicts ?? []).map((conflict) => (
                  <div className={styles["identity-conflict"]} key={conflict.id}>
                    <div className={styles["identity-conflict-heading"]}>
                      <ShieldAlert size={20} />
                      <div>
                        <strong>Сайт изменил принадлежность ID группы</strong>
                        <span>
                          Требуется решение администратора перед следующим
                          обновлением.
                        </span>
                      </div>
                    </div>
                    <div
                      className={styles["identity-conflict-transition"]}
                      aria-label={`${conflict.existing_name} изменено на ${conflict.incoming_name}`}
                    >
                      <div>
                        <span>Сейчас в базе</span>
                        <strong>{conflict.existing_name}</strong>
                      </div>
                      <ArrowRight size={18} />
                      <div>
                        <span>Пришло с сайта</span>
                        <strong>{conflict.incoming_name}</strong>
                      </div>
                    </div>
                    <div className={styles["identity-conflict-meta"]}>
                      <span>ID источника: {conflict.external_group_id}</span>
                      <span>
                        Обнаружено: {formatDateTime(conflict.first_seen_at)}
                      </span>
                      <span>
                        Повторений: {number.format(conflict.occurrences)}
                      </span>
                    </div>
                    <div className={styles["identity-conflict-impact"]}>
                      <Users size={15} />
                      <span>
                        {number.format(conflict.subscription_count)} подписок ·{" "}
                        {number.format(conflict.default_group_count)} основных
                        групп · {number.format(conflict.chat_count)} групповых
                        чатов · {number.format(conflict.lesson_count)} старых
                        занятий
                      </span>
                    </div>
                    <div className={styles["identity-conflict-actions"]}>
                      <button
                        className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
                        disabled={
                          !canOperate || busy === conflict.id || source.running
                        }
                        onClick={() =>
                          setIdentityResolution({
                            source,
                            conflict,
                            resolution: "new_group",
                          })
                        }
                      >
                        Создать новую группу
                      </button>
                      <button
                        className={classNames(buttonStyles["button"], buttonStyles["button-primary"])}
                        disabled={
                          !canOperate || busy === conflict.id || source.running
                        }
                        onClick={() =>
                          setIdentityResolution({
                            source,
                            conflict,
                            resolution: "rename",
                          })
                        }
                      >
                        Считать переименованием
                      </button>
                    </div>
                  </div>
                ))}

              {!archived && source.last_error && (
                <div className={styles["source-error"]}>
                  <strong>Последняя ошибка</strong>
                  <span>{source.last_error}</span>
                  {source.diagnostic_id && (
                    <details className={styles["source-diagnostic"]}>
                      <summary>Диагностика ответа источника</summary>
                      <dl>
                        <div>
                          <dt>Категория</dt>
                          <dd>{source.diagnostic_category}</dd>
                        </div>
                        <div>
                          <dt>Получено</dt>
                          <dd>
                            {formatDateTime(source.diagnostic_created_at)}
                          </dd>
                        </div>
                        <div>
                          <dt>HTTP</dt>
                          <dd>
                            {source.diagnostic_http_status || "нет ответа"}
                          </dd>
                        </div>
                        <div>
                          <dt>Тип ответа</dt>
                          <dd>
                            {source.diagnostic_content_type || "не указан"}
                          </dd>
                        </div>
                        <div>
                          <dt>Размер</dt>
                          <dd>
                            {number.format(source.diagnostic_response_size)}{" "}
                            байт
                          </dd>
                        </div>
                        <div>
                          <dt>Совпадений</dt>
                          <dd>
                            {number.format(source.diagnostic_occurrences)}
                          </dd>
                        </div>
                        <div>
                          <dt>Контрольная группа</dt>
                          <dd>{source.diagnostic_group_id || "—"}</dd>
                        </div>
                        <div>
                          <dt>SHA-256</dt>
                          <dd className={styles["diagnostic-hash"]}>
                            {source.diagnostic_response_sha256 || "—"}
                          </dd>
                        </div>
                      </dl>
                      {source.diagnostic_response_preview && (
                        <pre>{source.diagnostic_response_preview}</pre>
                      )}
                    </details>
                  )}
                </div>
              )}

              {!archived &&
                reviewable.map((snapshot) => (
                  <div className={styles["snapshot-quarantine"]} key={snapshot.id}>
                    <div className={styles["snapshot-quarantine-heading"]}>
                      <ShieldAlert size={20} />
                      <div>
                        <strong>
                          {snapshot.status === "staged"
                            ? "Тестовый снимок коннектора ожидает проверки"
                            : "Новый снимок ожидает проверки"}
                        </strong>
                        <span>
                          {formatDateTime(snapshot.created_at)} ·{" "}
                          {number.format(snapshot.group_count)} групп ·{" "}
                          {number.format(snapshot.lesson_count)} занятий
                        </span>
                      </div>
                    </div>
                    <ul>
                      {snapshot.anomaly_reasons.map((reason) => (
                        <li
                          key={`${snapshot.id}-${reason.code}-${reason.message}`}
                        >
                          {reason.message}
                        </li>
                      ))}
                    </ul>
                    {!snapshot.publishable && (
                      <p>
                        Снимок содержит структурные ошибки и не может быть
                        опубликован вручную.
                      </p>
                    )}
                    <div className={styles["snapshot-quarantine-actions"]}>
                      <button
                        className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
                        disabled={busy === snapshot.id}
                        onClick={() =>
                          setReviewing({
                            snapshot,
                            sourceName: source.university_name,
                            approvalOnly: source.lifecycle_status !== "active",
                          })
                        }
                      >
                        <Eye size={15} /> Изучить данные
                      </button>
                      <button
                        className={classNames(buttonStyles["button"], buttonStyles["button-danger-soft"])}
                        disabled={busy === snapshot.id}
                        onClick={() => void rejectSnapshot(snapshot.id)}
                      >
                        <X size={15} /> Отклонить
                      </button>
                      <button
                        className={classNames(buttonStyles["button"], buttonStyles["button-primary"])}
                        disabled={busy === snapshot.id || !snapshot.publishable}
                        onClick={() => void publishSnapshot(snapshot.id)}
                      >
                        <Check size={15} />{" "}
                        {source.lifecycle_status === "active"
                          ? "Подтвердить публикацию"
                          : "Одобрить для активации"}
                      </button>
                    </div>
                  </div>
                ))}
            </article>
          );
        })}
      </section>
      {reviewing && (
        <SnapshotReviewDialog
          snapshot={reviewing.snapshot}
          sourceName={reviewing.sourceName}
          approvalOnly={reviewing.approvalOnly}
          busy={busy === reviewing.snapshot.id}
          onClose={() => setReviewing(null)}
          onPublish={() => publishSnapshot(reviewing.snapshot.id)}
          onReject={() => rejectSnapshot(reviewing.snapshot.id)}
        />
      )}
      {deleteTarget && (
        <DeleteSourceDialog
          source={deleteTarget}
          busy={busy === deleteTarget.id}
          onCancel={() => setDeleteTarget(null)}
          onConfirm={() => void removeSource(deleteTarget)}
        />
      )}
      {identityResolution && (
        <IdentityConflictDialog
          source={identityResolution.source}
          conflict={identityResolution.conflict}
          resolution={identityResolution.resolution}
          busy={busy === identityResolution.conflict.id}
          onCancel={() => setIdentityResolution(null)}
          onConfirm={() => void resolveIdentityConflict()}
        />
      )}
    </div>
  );
}

function IdentityConflictDialog({
  source,
  conflict,
  resolution,
  busy,
  onCancel,
  onConfirm,
}: {
  source: SourceView;
  conflict: GroupIdentityConflict;
  resolution: "rename" | "new_group";
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const rename = resolution === "rename";
  return (
    <DialogPortal>
      <div className={dialogStyles["dialog-backdrop"]} role="presentation">
        <section
          className={classNames(dialogStyles["confirm-dialog"], styles["identity-conflict-dialog"])}
          role="dialog"
          aria-modal="true"
          aria-labelledby="identity-conflict-title"
        >
          <span className={dialogStyles["dialog-warning-icon"]}>
            <ShieldAlert size={19} />
          </span>
          <h2 id="identity-conflict-title">
            {rename ? "Подтвердить переименование?" : "Создать новую группу?"}
          </h2>
          <p>
            Источник {source.university_name} использовал ID{" "}
            <strong>{conflict.external_group_id}</strong> сначала для «
            {conflict.existing_name}», а теперь для «{conflict.incoming_name}».
          </p>
          {rename ? (
            <p className={dialogStyles["dialog-note"]}>
              Название существующей группы изменится. Все её подписки, настройки
              чатов, ручные правки и история останутся привязаны к той же
              группе.
            </p>
          ) : (
            <p className={dialogStyles["dialog-note"]}>
              «{conflict.existing_name}» сохранится как отдельная старая группа
              вместе с подписками и ручными правками. Для «
              {conflict.incoming_name}» будет создана новая группа.
            </p>
          )}
          <p>
            После подтверждения Scheduler сразу повторит обновление источника.
          </p>
          <div className={dialogStyles["dialog-actions"]}>
            <button
              className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
              disabled={busy}
              data-dialog-dismiss
              onClick={onCancel}
            >
              Отмена
            </button>
            <button
              className={classNames(buttonStyles["button"], buttonStyles["button-primary"])}
              disabled={busy}
              onClick={onConfirm}
            >
              {busy
                ? "Применение…"
                : rename
                  ? "Да, это переименование"
                  : "Да, создать новую"}
            </button>
          </div>
        </section>
      </div>
    </DialogPortal>
  );
}

function DeleteSourceDialog({
  source,
  busy,
  onCancel,
  onConfirm,
}: {
  source: SourceView;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <DialogPortal>
      <div className={dialogStyles["dialog-backdrop"]} role="presentation">
        <section
          className={dialogStyles["confirm-dialog"]}
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-source-title"
        >
          <span className={dialogStyles["dialog-danger-icon"]}>
            <Trash2 size={19} />
          </span>
          <h2 id="delete-source-title">
            Архивировать источник {source.university_name}?
          </h2>
          <p>
            Источник перестанет запускаться и исчезнет из рабочего списка.
            Настройки, история запусков, диагностика и снимки сохранятся.
          </p>
          <p className={dialogStyles["dialog-note"]}>
            Уже опубликованные группы и занятия останутся в базе и перестанут
            автоматически обновляться. Источник можно восстановить на вкладке
            «Архив».
          </p>
          <div className={dialogStyles["dialog-actions"]}>
            <button
              className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
              disabled={busy}
              data-dialog-dismiss
              onClick={onCancel}
            >
              Отмена
            </button>
            <button
              className={classNames(buttonStyles["button"], buttonStyles["button-danger"])}
              disabled={busy}
              onClick={onConfirm}
            >
              <Trash2 size={15} /> {busy ? "Архивация…" : "Перенести в архив"}
            </button>
          </div>
        </section>
      </div>
    </DialogPortal>
  );
}
