import icon from "./scheduler.svg?no-inline";
import styles from "./SchedulerMark.module.css";

export function SchedulerMark({ size = 34 }: { size?: number }) {
  return (
    <svg
      className={styles.mark}
      width={size}
      height={size}
      viewBox="-11.5 -100 800 800"
      aria-hidden="true"
      focusable="false"
    >
      <use href={icon + "#upper"} />
      <use href={icon + "#middle"} />
      <use href={icon + "#lower"} />
    </svg>
  );
}
