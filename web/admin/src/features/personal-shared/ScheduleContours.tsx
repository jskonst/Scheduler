import styles from "./ScheduleContours.module.css";

export function ScheduleContours() {
  return (
    <svg
      className={styles.contours}
      viewBox="0 0 360 200"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      {Array.from({ length: 19 }, (_, i) => (
        <path
          key={i}
          pathLength={1}
          d={`M ${65 + i * 16} 210 C 170 ${140 + i * 6}, ${225 + i * 8} ${190 - i * 6}, 375 ${-70 + i * 11}`}
        />
      ))}
    </svg>
  );
}
