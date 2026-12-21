import { useId, useState } from "react";
import { ArrowUpRight, ChartColumn, ChartSpline } from "lucide-react";
import { classNames } from "../../../../shared/classNames";
import { number } from "../../shared/lib/format";
import type { TrendPoint } from "../../shared/model";
import { EmptyBlock } from "../../ui";
import layout from "../../ui/layout/Layout.module.css";
import styles from "./ActivityChart.module.css";

const compact = new Intl.NumberFormat("ru-RU", { notation: "compact", maximumFractionDigits: 1 });
const weekday = new Intl.DateTimeFormat("ru-RU", { weekday: "short", timeZone: "UTC" });
const date = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short", timeZone: "UTC" });

function chartScale(max: number) {
  const scale = 10 ** Math.floor(Math.log10(Math.max(1, max / 4)));
  return Math.max(4, Math.ceil(max / (4 * scale)) * 4 * scale);
}

export function ActivityChart({ trend, onOpen }: { trend: TrendPoint[]; onOpen: () => void }) {
  const fill = useId();
  const [bars, setBars] = useState(true);
  const [active, setActive] = useState<number | null>(null);
  const ceiling = chartScale(Math.max(0, ...trend.map((point) => point.records)));
  const total = trend.reduce((sum, point) => sum + point.records, 0);
  const points = trend.map((point, i) => ({
    ...point,
    x: trend.length === 1 ? 50 : (i * 100) / (trend.length - 1),
    y: 100 - (point.records / ceiling) * 100,
  }));
  const line = points
    .map(({ x, y }, i) => {
      if (!i) return `M${x},${y}`;
      const prev = points[i - 1];
      const mid = (prev.x + x) / 2;
      return `C${mid},${prev.y} ${mid},${y} ${x},${y}`;
    })
    .join(" ");
  const selected = active === null ? undefined : points[active];

  return (
    <article className={classNames(layout["card-surface"], styles.activity)}>
      <div className={styles.heading}>
        <button
          className={styles.link}
          onClick={onOpen}
          aria-label="Получено записей — открыть запуски парсеров"
        >
          Получено записей <ArrowUpRight size={18} />
        </button>
        <div className={styles.toggle} role="group" aria-label="Вид графика">
          <button aria-pressed={bars} aria-label="Столбцы" onClick={() => setBars(true)}>
            <ChartColumn size={17} />
          </button>
          <button aria-pressed={!bars} aria-label="Линия" onClick={() => setBars(false)}>
            <ChartSpline size={17} />
          </button>
        </div>
      </div>
      {points.length === 0 ? (
        <EmptyBlock title="Истории пока нет" text="График появится после первых запусков." />
      ) : (
        <>
          <div className={styles.summary} aria-live="polite">
            <strong>{number.format(selected?.records ?? total)}</strong>
            {selected ? (
              <span>
                {date.format(new Date(selected.date))} · Успешно {selected.success} · Ошибок{" "}
                {selected.failed}
              </span>
            ) : (
              <span>{points.length === 7 ? "За 7 дней" : "За период"}</span>
            )}
            {active === null && trend.some((day) => day.failed > 0) && (
              <span className={styles.legend} data-bars={bars}>
                Дни с ошибками
              </span>
            )}
          </div>
          <div
            className={styles.plot}
            data-bars={bars}
            onPointerLeave={() => setActive(null)}
            onPointerMove={(event) => {
              if (event.pointerType === "touch") return;
              const rect = event.currentTarget.getBoundingClientRect();
              const t = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
              setActive(
                bars
                  ? Math.min(points.length - 1, Math.floor(t * points.length))
                  : Math.round(t * (points.length - 1)),
              );
            }}
          >
            {[0, 1, 2, 3, 4].map((tick) => (
              <div key={tick} className={styles.grid} style={{ bottom: tick * 25 + "%" }}>
                <span>{compact.format((ceiling * tick) / 4)}</span>
              </div>
            ))}
            {!bars && (
              <svg aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">
                <defs>
                  <linearGradient id={fill} x1="0" x2="0" y1="0" y2="1">
                    <stop stopColor="currentColor" stopOpacity=".26" />
                    <stop offset="1" stopColor="currentColor" stopOpacity=".015" />
                  </linearGradient>
                </defs>
                {points.length > 1 && (
                  <path
                    className={styles.area}
                    d={line + " L100,100 H0 Z"}
                    fill={"url(#" + fill + ")"}
                  />
                )}
                <path
                  d={line}
                  className={styles.line}
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="3"
                  vectorEffect="non-scaling-stroke"
                />
              </svg>
            )}
            {points.map(({ x, y, records, failed, date: day }, i) => (
              <button
                key={day}
                className={styles.day}
                data-error={Boolean(failed)}
                data-active={active === i}
                style={
                  bars
                    ? { left: ((i + 0.5) * 100) / points.length + "%", width: 100 / points.length + "%" }
                    : { left: x + "%" }
                }
                onFocus={() => setActive(i)}
                onBlur={() => setActive(null)}
                onClick={() => setActive(i)}
                aria-label={
                  date.format(new Date(day)) +
                  ", записей " +
                  number.format(records) +
                  ", ошибок " +
                  failed
                }
              >
                {bars ? (
                  <b style={{ height: 100 - y + "%", animationDelay: i * 48 + "ms" }} />
                ) : (
                  <i style={{ top: y + "%" }} />
                )}
                <span>{weekday.format(new Date(day))}</span>
              </button>
            ))}
          </div>
        </>
      )}
    </article>
  );
}
