import { classNames } from "../../../../shared/classNames";
import styles from "./DismissibleNotice.module.css";
import { useEffect, useId, useState, type ReactNode } from "react";
import { CircleGauge, X, type LucideIcon } from "lucide-react";
import { useViewState } from "../../shared/hooks/useViewState";

function fingerprint(signature: string) {
  let hash = 2166136261;
  for (let i = 0; i < signature.length; i++) {
    hash = Math.imul(hash ^ signature.charCodeAt(i), 16777619);
  }
  return hash.toString(36);
}

function readDismissal(key: string) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function DismissibleNotice({
  id,
  operatorId,
  signature,
  title,
  children,
  action,
  tone = "warning",
  icon: Icon = CircleGauge,
  className = "",
  role,
}: {
  id: string;
  operatorId?: string;
  signature: string | null;
  title: string;
  children: ReactNode;
  action?: ReactNode;
  tone?: "warning" | "neutral";
  icon?: LucideIcon;
  className?: string;
  role?: "alert";
}) {
  const headingID = useId();
  const key = operatorId ? `scheduler:notice:${operatorId}:${id}` : `notice:${id}`;
  const version = operatorId && signature !== null ? fingerprint(signature) : signature;
  const [saved] = useState(() => operatorId ? readDismissal(key) : null);
  const [dismissed, setDismissed] = useViewState(key, saved);

  useEffect(() => {
    if (dismissed === null || dismissed === version) return;
    setDismissed(null);
    if (operatorId && readDismissal(key) === dismissed) {
      try {
        localStorage.removeItem(key);
      } catch {
        return;
      }
    }
  }, [dismissed, version, setDismissed, operatorId, key]);

  function dismiss() {
    setDismissed(version);
    if (operatorId && version !== null) {
      try {
        localStorage.setItem(key, version);
      } catch {
        return;
      }
    }
  }

  if (version === null || dismissed === version) return null;

  return (
    <section
      className={classNames(styles["operations-warning"], styles["dismissible-notice"], styles[`notice-${tone}`], className)}
      aria-labelledby={headingID}
      role={role}
    >
      <Icon size={20} aria-hidden="true" />
      <div className={styles["notice-copy"]}>
        <strong id={headingID}>{title}</strong>
        {children}
      </div>
      {action && <div className={styles["notice-action"]}>{action}</div>}
      <button
        type="button"
        className={styles["notice-dismiss"]}
        aria-label={`Скрыть уведомление «${title}»`}
        title={operatorId ? "Скрыть до изменения состояния" : "Скрыть уведомление"}
        onClick={dismiss}
      >
        <X size={18} aria-hidden="true" />
      </button>
    </section>
  );
}
