import { useState } from "react";
import { GraduationCap, Send, MessageCircle, Smartphone, Radio, Play } from "lucide-react";
import type { Settings, Act } from "./model";
import styles from "./Assistant.module.css";

const channels = [
  ["telegram", "Telegram", Send],
  ["max", "MAX", MessageCircle],
  ["mini", "Миниапп", Smartphone],
] as const;

type Props = {
  config: Settings;
  busy: boolean;
  owner: boolean;
  act: Act;
  pending: boolean;
  connected: boolean;
};

export function Controls(props: Props) {
  const { config, busy, owner, act } = props;
  return (
    <div className={styles.grid}>
      <section>
        <h3>
          <Radio size={19} /> Каналы
        </h3>
        <p>Изменения применяются со следующего сообщения. Перезапуск не нужен.</p>
        <div>
          {channels.map(([surface, name, Icon]) => {
            const enabled = config[`${surface}_enabled`];
            const available = surface === "max" ? config.max_available : config.telegram_available;
            const status = !available
              ? "Бот выключен в настройках"
              : !config.enabled
                ? "Общая пауза"
                : enabled
                  ? props.connected
                    ? "Принимает запросы"
                    : "Модель недоступна"
                  : "AI выключен";
            return (
              <div className={styles.channel} key={surface}>
                <span className={styles.icon}>
                  <Icon size={20} />
                </span>
                <div>
                  <strong>{name}</strong>
                  <small>{status}</small>
                </div>
                <button
                  type="button"
                  className={styles.switch}
                  role="switch"
                  aria-label={surface === "mini" ? "AI в миниаппе" : "AI в " + name}
                  disabled={busy || !owner}
                  aria-checked={enabled}
                  onClick={() => void act("toggle", { surface, enabled: !enabled, version: config.version })}
                />
              </div>
            );
          })}
        </div>
        {config.enabled &&
          !(
            (config.telegram_available && (config.telegram_enabled || config.mini_enabled)) ||
            (config.max_available && config.max_enabled)
          ) && (
            <p className={styles.warning}>
              Нет доступных каналов. Проверьте переключатели AI и настройки ботов.
            </p>
          )}
        <small>При отключении неподтверждённые действия помощника в выбранном канале отменяются.</small>
      </section>
      <Training key={[config.threshold, config.interval_days].join("-")} {...props} />
    </div>
  );
}

function Training({ config, busy, owner, act, pending }: Props) {
  const auto = config.auto_training;
  const [threshold, setThreshold] = useState(String(config.threshold));
  const [interval, setInterval] = useState(String(config.interval_days));
  const changed = +threshold !== config.threshold || +interval !== config.interval_days;
  return (
    <section>
      <div className={styles.row}>
        <h3>
          <GraduationCap size={21} /> Автообучение
        </h3>
        <button
          type="button"
          className={styles.switch}
          role="switch"
          aria-label="Автообучение"
          aria-checked={auto}
          disabled={busy || !owner}
          onClick={() =>
            void act("toggle", { surface: "auto_training", enabled: !auto, version: config.version })
          }
        />
      </div>
      <p>
        {auto
          ? "Обучение начнётся при достижении любого из двух условий."
          : "Новые запуски по расписанию и числу примеров приостановлены. Ручной запуск доступен."}
      </p>
      <form
        className={styles.training}
        onSubmit={(e) => {
          e.preventDefault();
          if (changed && owner && !busy)
            void act("settings", {
              threshold: +threshold,
              interval_days: +interval,
              version: config.version,
            });
        }}
      >
        <div className={styles.fields}>
          <label>
            Одобренных примеров
            <input
              type="number"
              min={1}
              max={1000000}
              required
              disabled={!owner || busy}
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
            />
          </label>
          <label>
            Интервал в днях
            <input
              type="number"
              min={1}
              max={3650}
              required
              disabled={!owner || busy}
              value={interval}
              onChange={(e) => setInterval(e.target.value)}
            />
          </label>
        </div>
        {owner && (
          <div className={styles.actions}>
            <button className={styles.primary} disabled={busy || !changed}>
              Сохранить
            </button>
            <button type="button" disabled={busy || pending || changed} onClick={() => void act("train")}>
              <Play size={15} />
              {pending ? "Задание в очереди или в работе" : "Запустить вручную"}
            </button>
          </div>
        )}
        <small>
          {changed ? "Есть несохранённые изменения. " : ""}Переключатель действует сразу. Текущее обучение
          продолжится независимо от ответов AI. Новую версию публикует владелец.
        </small>
      </form>
    </section>
  );
}
