import { SchedulerMark } from "../../../../shared/brand/SchedulerMark";
import { classNames } from "../../../../shared/classNames";
import styles from "./LogoMark.module.css";
import stateStyles from "../state/State.module.css";

export function LogoMark({ compact = false }: { compact?: boolean }) {
  return (
    <div
      className={classNames(styles["logo-lockup"], compact ? stateStyles["is-compact"] : undefined)}
      aria-label="Scheduler Admin"
    >
      <SchedulerMark size={compact ? 30 : 36} />
      {!compact && (
        <div>
          <strong>Scheduler</strong>
          <span>админ-панель</span>
        </div>
      )}
    </div>
  );
}
