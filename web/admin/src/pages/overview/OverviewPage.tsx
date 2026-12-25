import { formatDateTime, formatDuration, number, relativeTime } from "../../shared/lib/format";
import { classNames } from "../../../../shared/classNames";
import layoutStyles from "../../ui/layout/Layout.module.css";
import styles from "./OverviewPage.module.css";
import buttonStyles from "../../ui/button/Button.module.css";
import progressStyles from "../../ui/progress/Progress.module.css";
import { ActivityChart } from "./ActivityChart";
import { useEffect, useState } from "react";
import {
  ArrowUpRight,
  BookOpenCheck,
  CalendarClock,
  ChevronRight,
  ChevronDown,
  Search,
  CircleGauge,
  PencilLine,
  RefreshCw,
  UsersRound,
} from "lucide-react";
import { api } from "../../shared/api";
import { EmptyBlock, ErrorBlock, LoadingBlock, SectionTitle, SourceGlyph, StatusPill } from "../../ui";
import { useRemote } from "../../shared/hooks";
import { DismissibleNotice } from "../../ui/notice/DismissibleNotice";
import type { ViewName } from "../../app/layout/AppLayout";
import type { LogTab } from "../logs/LogsPage";

export function OverviewPage({
  operatorId,
  onNavigate,
  canEdit = false,
  canOperate = false,
  canViewUsers = false,
}: {
  operatorId?: string;
  canEdit?: boolean;
  canOperate?: boolean;
  canViewUsers?: boolean;
  onNavigate: (view: ViewName, tab?: LogTab) => void;
}) {
  const [query, setQuery] = useState("");
  const { data, loading, error, reload } = useRemote(() => api.dashboard(), []);

  useEffect(() => {
    const timer = window.setInterval(() => void reload(), 15_000);
    return () => window.clearInterval(timer);
  }, [reload]);

  if (loading && !data) return <LoadingBlock rows={6} />;
  if (error && !data) return <ErrorBlock message={error} retry={reload} />;
  if (!data) return null;

  const openParserRuns = () => onNavigate("logs", "parsers");
  const recent = data.recent_logs.filter((log) =>
    log.university_name.toLocaleLowerCase("ru").includes(query.trim().toLocaleLowerCase("ru")),
  );
  const operations = data.operations;
  const sourceSignature =
    operations.sources_stale + operations.sources_error + operations.sources_quarantined > 0
      ? JSON.stringify([
          operations.sources_stale,
          operations.sources_error,
          operations.sources_quarantined,
          data.sources
            .filter((source) => ["stale", "error", "quarantined", "empty"].includes(source.health))
            .map((source) => [source.id, source.health, source.last_error, source.quarantined_count])
            .sort((a, b) => String(a[0]).localeCompare(String(b[0]))),
        ])
      : null;
  const pending = operations.pending_notifications + operations.pending_outbox;
  const failed = operations.failed_notifications + operations.failed_outbox;
  const deliverySignature =
    pending + failed > 0
      ? JSON.stringify([
          operations.failed_notifications,
          operations.failed_outbox,
          operations.failed_service_updates ?? 0,
          operations.last_delivery_failure_at ?? null,
        ])
      : null;
  const daily = operations.daily_worker;
  const dailyStale = Boolean(
    daily?.last_finished_at &&
      Date.parse(operations.checked_at) - Date.parse(daily.last_finished_at) > 180_000,
  );
  const dailySignature = !daily
    ? null
    : JSON.stringify([
        daily.last_error,
        daily.last_failures > 0,
        Boolean(daily.last_finished_at),
        dailyStale,
      ]);
  const dailyHealthy = Boolean(
    daily?.last_finished_at && !daily.last_error && !daily.last_failures && !dailyStale,
  );

  const universityCount = new Intl.PluralRules("ru-RU").select(data.stats.universities);
  const universityLabel =
    universityCount === "one"
      ? "университет"
      : universityCount === "few"
        ? "университета"
        : "университетов";
  const dailyNotice = (
    <DismissibleNotice
      id="overview-daily"
      operatorId={operatorId}
      title="Ежедневная отправка расписания"
      signature={dailySignature}
      tone={dailyHealthy ? "neutral" : "warning"}
      icon={CalendarClock}
    >
      <span>
        {daily?.last_finished_at
          ? `Последняя проверка: ${new Date(daily.last_finished_at).toLocaleString("ru-RU")}. Обработано: ${daily.last_processed}.`
          : "Проверка ещё не выполнялась."}
        {dailyStale && " Проверка давно не выполнялась."}
        {daily?.last_error && ` Ошибка: ${daily.last_error}`}
      </span>
    </DismissibleNotice>
  );

  return (
    <div className={classNames(layoutStyles["page-stack"], styles["overview-page"])}>
      <div className={classNames(layoutStyles["page-intro"], styles["overview-intro"])}>
        <div>
          <h2>Сводка на сегодня</h2>
          <p>
            <time>
              {new Intl.DateTimeFormat("ru-RU", {
                weekday: "long",
                day: "numeric",
                month: "long",
              }).format(new Date())}
            </time>
            <span>Автообновление каждые 15 с</span>
          </p>
        </div>
        <div className={layoutStyles["intro-actions"]}>
          <button
            className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
            disabled={loading}
            aria-busy={loading}
            onClick={() => void reload()}
          >
            <RefreshCw size={16} className={loading ? progressStyles["refresh-spinning"] : undefined} />{" "}
            Обновить
          </button>
          <button
            className={classNames(buttonStyles["button"], buttonStyles["button-primary"])}
            disabled={!canEdit}
            onClick={() => onNavigate("editor")}
          >
            <PencilLine size={16} /> Открыть редактор
          </button>
        </div>
      </div>

      <DismissibleNotice
        id="overview-sources"
        operatorId={operatorId}
        title="Проблемы источников"
        signature={sourceSignature}
        action={
          <button
            className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
            disabled={!canOperate}
            onClick={() => onNavigate("sources")}
          >
            Проверить источники
          </button>
        }
      >
        <span>
          Устарели: {operations.sources_stale}. Ошибки: {operations.sources_error}. На проверке:{" "}
          {operations.sources_quarantined}.
        </span>
      </DismissibleNotice>
      <DismissibleNotice
        id="overview-delivery"
        operatorId={operatorId}
        title="Доставка сообщений"
        signature={deliverySignature}
        action={
          <button
            className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
            onClick={() => onNavigate("logs", "delivery")}
          >
            Открыть диагностику
          </button>
        }
      >
        <span>
          Ожидают: {pending}. Ошибки: {failed}. Массовая отправка занимает время.
          <br />
          Рассылки: {operations.pending_service_updates ?? 0} ожидают,{" "}
          {operations.failed_service_updates ?? 0} ошибок. Запросы согласия:{" "}
          {operations.pending_service_updates_prompts ?? 0}.
        </span>
      </DismissibleNotice>
      {!dailyHealthy && dailyNotice}

      <div className={styles.highlights}>
        <section className={styles["metric-strip"]}>
          <Metric
            icon={BookOpenCheck}
            value={number.format(data.stats.lessons)}
            label="занятий в расписании"
            note={`Групп · ${number.format(data.stats.groups)}`}
            destination="Расписание"
            onOpen={() => onNavigate("data")}
          />
          <Metric
            icon={UsersRound}
            value={number.format(data.stats.users)}
            label="пользователей бота"
            note={`Подписок · ${number.format(data.stats.subscriptions)}`}
            destination="Пользователи"
            onOpen={canViewUsers ? () => onNavigate("users") : undefined}
          />
          <Metric
            icon={CircleGauge}
            value={`${data.stats.success_rate}%`}
            label="успешных запусков"
            note="За 7 дней"
            destination="Запуски парсеров"
            onOpen={openParserRuns}
          />
          <Metric
            icon={CalendarClock}
            value={String(data.stats.universities)}
            label="Вузы"
            description={universityLabel}
            note="Источники расписаний"
            destination="Источники"
            onOpen={canOperate ? () => onNavigate("sources") : undefined}
          />
        </section>

        <ActivityChart trend={data.trend} onOpen={openParserRuns} />
      </div>
      <section className={styles["overview-main-grid"]}>
        <article
          className={classNames(
            layoutStyles["card-surface"],
            classNames(
              styles["source-overview-card"],
              canOperate ? styles["overview-navigable"] : undefined,
            ),
          )}
        >
          {canOperate && (
            <button
              type="button"
              className={styles["overview-card-link"]}
              aria-label="Открыть источники"
              onClick={() => onNavigate("sources")}
            />
          )}
          <SectionTitle
            title="Источники"
            action={
              canOperate && (
                <span className={styles["overview-card-hint"]} aria-hidden="true">
                  Настроить <ChevronRight size={15} />
                </span>
              )
            }
          />
          <div className={styles["source-overview-list"]}>
            {!data.sources.length && (
              <EmptyBlock title="Источников пока нет" text="Здесь появятся подключённые вузы." />
            )}
            {data.sources.map((source) => (
              <article key={source.id}>
                <SourceGlyph name={source.university_name} />
                <div>
                  <strong>{source.university_name}</strong>
                  <span>
                    {source.running
                      ? "Обновляется сейчас"
                      : `Последний запуск ${relativeTime(source.last_run_at)}`}
                  </span>
                  <span>
                    Публикация:{" "}
                    {source.last_published_at ? relativeTime(source.last_published_at) : "ещё не было"}
                  </span>
                </div>
                <div className={styles["source-overview-counts"]}>
                  <strong>{number.format(source.lesson_count)}</strong>
                  <span>занятий</span>
                </div>
                <StatusPill health={source.health} />
              </article>
            ))}
          </div>
        </article>
        <section className={classNames(styles["recent-section"], layoutStyles["card-surface"])}>
          <SectionTitle
            title="Последние запуски"
            action={
              <div className={styles.historyTools}>
                <label>
                  <Search size={15} aria-hidden="true" />
                  <input
                    type="search"
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    aria-label="Поиск по последним запускам"
                    placeholder="Поиск по вузу"
                  />
                </label>
                <button className={buttonStyles["text-button"]} onClick={openParserRuns}>
                  Вся история <ChevronRight size={15} />
                </button>
              </div>
            }
          />
          {data.recent_logs.length === 0 ? (
            <EmptyBlock title="Запусков пока нет" text="История появится после первого обновления." />
          ) : (
            <div className={styles.history}>
              <div className={styles.columns} aria-hidden="true">
                <span>Источник</span>
                <span>Начало</span>
                <span>Записей</span>
                <span>Статус</span>
              </div>
              {recent.length === 0 && <p>В последних запусках такого вуза нет.</p>}
              {recent.map((log) => (
                <details key={log.id}>
                  <summary>
                    <strong>{log.university_name}</strong>
                    <span>{formatDateTime(log.started_at)}</span>
                    <span>{number.format(log.records_fetched)}</span>
                    <StatusPill health={log.status} />
                    <ChevronDown size={16} aria-hidden="true" />
                  </summary>
                  <div className={styles.detail}>
                    <span>
                      Длительность <strong>{formatDuration(log.duration_ms)}</strong>
                    </span>
                    <span>
                      Завершение{" "}
                      <strong>{log.finished_at ? formatDateTime(log.finished_at) : "—"}</strong>
                    </span>
                    {log.error_message && <p>{log.error_message}</p>}
                  </div>
                </details>
              ))}
            </div>
          )}
        </section>
      </section>
      {dailyHealthy && dailyNotice}
    </div>
  );
}

function Metric({
  icon: Icon,
  value,
  label,
  description = label,
  note,
  destination,
  onOpen,
}: {
  icon: typeof BookOpenCheck;
  value: string;
  label: string;
  description?: string;
  note: string;
  destination: string;
  onOpen?: () => void;
}) {
  return (
    <article data-surface-light className={onOpen ? styles["overview-navigable"] : undefined}>
      {onOpen && (
        <>
          <button
            type="button"
            className={styles["overview-card-link"]}
            aria-label={`${value} ${description} — открыть раздел «${destination}»`}
            onClick={onOpen}
          />
          <ArrowUpRight className={styles["metric-link-arrow"]} size={16} aria-hidden="true" />
        </>
      )}
      {destination === "Расписание" && (
        <svg
          aria-hidden="true"
          className={styles.contour}
          viewBox="0 0 220 140"
          preserveAspectRatio="none"
        >
          {Array.from({ length: 16 }, (_, i) => (
            <path
              key={i}
              pathLength={1}
              d={`M${40 + i * 12} 153 C 140 94 174 ${161 - i * 9} 238 ${12 + i * 7}`}
            />
          ))}
        </svg>
      )}
      <span className={styles["metric-icon"]}>
        <Icon size={19} />
      </span>
      <span className={styles.label}>{label}</span>
      <div>
        <strong key={value} className={styles["metric-value"]}>
          {value}
        </strong>
      </div>
      <em>{note}</em>
    </article>
  );
}
