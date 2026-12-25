import { ArrowUpRight, CalendarDays, Shield } from "lucide-react";
import { ScheduleContours } from "../../../features/personal-shared/ScheduleContours";
import styles from "./ServicePicker.module.css";

export function ServicePicker({ onPersonal }: { onPersonal: () => void }) {
  return (
    <section className={styles.picker} aria-labelledby="service-title">
      <h1 id="service-title">Куда перейдём?</h1>
      <div className={styles.options}>
        <button type="button" className={styles.personal} onClick={onPersonal}>
          <ScheduleContours />
          <CalendarDays className={styles.icon} aria-hidden="true" />
          <strong>Личное расписание</strong>
          <span>Ваши занятия, заметки и&nbsp;напоминания</span>
          <ArrowUpRight className={styles.arrow} aria-hidden="true" />
        </button>
        <a href="/#/editor">
          <Shield className={styles.icon} aria-hidden="true" />
          <strong>Админка</strong>
          <span>Общее расписание, источники и&nbsp;пользователи</span>
          <ArrowUpRight className={styles.arrow} aria-hidden="true" />
        </a>
      </div>
    </section>
  );
}
