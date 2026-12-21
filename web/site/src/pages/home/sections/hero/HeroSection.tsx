import { classNames } from "../../../../../../shared/classNames";
import styles from "./HeroSection.module.css";
import sectionStyles from "../../../../shared/ui/section/Section.module.css";
import linkStyles from "../../../../shared/ui/link/Link.module.css";
import { ArrowDown, GraduationCap } from "lucide-react";
import { SchedulePreview } from "./SchedulePreview";
import { Waves } from "./Waves";

export function HeroSection({ botURL }: { botURL: string }) {
  return (
    <section className={styles.hero} id="about">
      <Waves />
      <div className={classNames(sectionStyles["public-container"], styles.grid)}>
        <div className={styles.copy}>
          <div className={styles.audience}>
            <GraduationCap size={19} /> Для студентов и преподавателей
          </div>
          <h1>
            Расписание
            <br />
            <span>в Telegram</span>
          </h1>
          <p>
            Получайте план на день, узнавайте о переносах пар и меняйте расписание для себя прямо в боте.
          </p>
          <div className={styles.actions}>
            <a
              className={linkStyles["public-primary-button"]}
              href={botURL}
              target="_blank"
              rel="noreferrer"
            >
              <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                <path d="M2 10.8 20.6 3c1.3-.5 2 .12 1.7 1.7l-3.1 15.1c-.2 1.2-1 1.5-2.1.8l-5.8-4.3c-.8-.6-.9-1.1-.1-1.9l6.6-6.3c.4-.4.1-.7-.35-.4L8 13.6c-.7.4-1.2.5-2 .2l-4-1.3c-1.2-.4-1.2-1.2 0-1.7Z" />
              </svg>
              Открыть бота
            </a>
            <a className={linkStyles["public-secondary-button"]} href="#how-it-works">
              Как это работает <ArrowDown size={17} />
            </a>
          </div>
        </div>
        <SchedulePreview />
      </div>
    </section>
  );
}
