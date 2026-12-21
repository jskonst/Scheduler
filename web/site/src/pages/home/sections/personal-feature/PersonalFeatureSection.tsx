import { classNames } from "../../../../../../shared/classNames";
import sectionStyles from "../../../../shared/ui/section/Section.module.css";
import styles from "./PersonalFeatureSection.module.css";
import linkStyles from "../../../../shared/ui/link/Link.module.css";
import { useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  Check,
  MapPin,
  PencilLine,
  UserRound,
  CalendarX2,
} from "lucide-react";

const changes = [
  { title: "Аудитория", from: "А-206", to: "А-101", icon: MapPin },
  {
    title: "Замена",
    label: "Замена преподавателя",
    from: "Павлова Е. А.",
    to: "Орлова Н. В.",
    icon: UserRound,
  },
  { title: "Отмена", from: "По плану", to: "Отменено", icon: CalendarX2 },
];

export function PersonalFeatureSection({ botURL }: { botURL: string }) {
  const [selected, setSelected] = useState(0);
  const { icon: Icon, from, to } = changes[selected];
  return (
    <section
      id="personal"
      className={classNames(sectionStyles["public-section"], styles["public-personal-feature"])}
    >
      <div className={classNames(sectionStyles["public-container"], styles["public-personal-grid"])}>
        <div
          className={styles["public-personal-preview"]}
          data-reveal
          data-surface-light
          aria-label="Пример личной правки"
        >
          <div className={styles["public-personal-caption"]}>
            <PencilLine size={18} />
            <span>Ваши правки</span>
            <small>Пример</small>
          </div>
          <div className={styles["public-personal-lesson"]}>
            <span>09:50 — 11:20 · Лекция</span>
            <strong>Информационные технологии</strong>
            <p>Павлова Е. А. · А-206</p>
          </div>
          <div className={styles.options} role="group" aria-label="Примеры изменений">
            {changes.map(({ title, label }, i) => (
              <button
                key={title}
                aria-label={label}
                aria-pressed={i === selected}
                onClick={() => setSelected(i)}
              >
                {title}
              </button>
            ))}
          </div>
          <div className={styles["public-room-change"]} aria-live="polite">
            <Icon size={18} />
            <s key={from}>{from}</s>
            <ArrowRight key={from + to} size={18} />
            <strong key={selected}>{to}</strong>
          </div>
          <div className={styles["public-change-result"]}>
            <Check size={16} /> Изменено только для вас
          </div>
        </div>
        <div className={styles["public-personal-copy"]} data-reveal>
          <span className={sectionStyles["public-kicker"]}>Личное пространство</span>
          <h2>
            Общее расписание.
            <br />
            <span>Ваши детали.</span>
          </h2>
          <p>
            Другая аудитория, замена преподавателя или отмена пары — настройте расписание под себя в Mini
            App.
          </p>
          <ul>
            <li>
              <Check size={16} /> На одну дату или подтверждённые повторы
            </li>
            <li>
              <Check size={16} /> Те же правки в боте и напоминаниях
            </li>
            <li>
              <Check size={16} /> Расписание остальных остаётся прежним
            </li>
          </ul>
          <a className={linkStyles["public-text-link"]} href={botURL} target="_blank" rel="noreferrer">
            Открыть через бота <ArrowUpRight size={18} />
          </a>
        </div>
      </div>
    </section>
  );
}
