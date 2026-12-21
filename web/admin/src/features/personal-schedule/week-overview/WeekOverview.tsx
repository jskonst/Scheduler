import { useLayoutEffect, useRef, useState } from "react";
import { ChartColumn, X } from "lucide-react";
import { dateLabel, type Schedule } from "../../personal-shared/api";
import shared from "../../personal-shared/PersonalUI.module.css";
import styles from "./WeekOverview.module.css";

type Props = { days: Schedule["days"]; onPick: (date: string) => void };

export function WeekOverview({ days, onPick }: Props) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className={styles.trigger} onClick={() => setOpen(true)}>
        <ChartColumn size={17} /> Обзор недели
      </button>
      {open && <WeekDialog days={days} onClose={() => setOpen(false)} onPick={onPick} />}
    </>
  );
}

function WeekDialog({ days, onPick, onClose }: Props & { onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current!;
    element.showModal();
    window.dispatchEvent(new Event("scheduler:dialog-state"));
    return () => {
      element.close();
      window.dispatchEvent(new Event("scheduler:dialog-state"));
    };
  }, []);
  const counts = days.map((day) => day.lessons.filter((item) => !item.cancelled).length);
  const max = Math.max(1, ...counts);
  return (
    <dialog
      ref={dialog}
      className={shared["personal-dialog"] + " " + styles.panel}
      aria-labelledby="week-title"
      onCancel={onClose}
      onClick={(event) => {
        if (event.target === dialog.current) onClose();
      }}
    >
      <div className={styles.content}>
        <div className={styles.heading}>
          <h2 id="week-title">Обзор недели</h2>
          <button onClick={onClose} aria-label="Закрыть">
            <X size={20} />
          </button>
        </div>
        <p>
          {dateLabel(days[0].date)} — {dateLabel(days[days.length - 1].date)}
        </p>
        <div className={styles.summary}>
          <div>
            <strong>{counts.reduce((sum, n) => sum + n, 0)}</strong> Всего занятий
          </div>
          <div>
            <strong>{counts.filter((count) => count === 0).length}</strong> Без занятий
          </div>
        </div>
        <div className={styles.chart}>
          {days.map(({ date }, i) => (
            <button
              key={date}
              aria-label={dateLabel(date) + ", занятий: " + counts[i]}
              onClick={() => {
                dialog.current?.close();
                onClose();
                onPick(date);
              }}
            >
              <strong>{counts[i]}</strong>
              <span>
                <i style={{ height: (counts[i] / max) * 100 + "%", animationDelay: i * 45 + "ms" }} />
              </span>
              {new Date(date + "T12:00:00").toLocaleDateString("ru-RU", { weekday: "short" })}
            </button>
          ))}
        </div>
        <p>Выберите день, чтобы перейти к занятиям.</p>
      </div>
    </dialog>
  );
}
