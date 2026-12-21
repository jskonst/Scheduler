import sectionStyles from "../../../../shared/ui/section/Section.module.css";
import styles from "./StatusSection.module.css";
import statusStyles from "../../../../shared/ui/status/Status.module.css";
import { CheckCircle2, Clock3, ExternalLink } from "lucide-react";
import type { PublicSourceStatus } from "../../../../features/public-info/model";

const stateText: Record<PublicSourceStatus["state"], string> = {
  current: "данные актуальны",
  stale: "обновление задерживается",
  error: "источник временно недоступен",
  disabled: "обновление приостановлено",
};

export function StatusSection({
  sources,
  universities,
}: {
  sources: PublicSourceStatus[];
  universities: string[];
}) {
  const names = new Set([...universities, ...sources.map((source) => source.university_name)]);
  return (
    <div id="status" className={styles["public-status-list"]}>
      {!names.size && (
        <p className={sectionStyles["public-empty-state"]}>
          Список вузов пока недоступен. Его можно проверить в боте.
        </p>
      )}
      {Array.from(names, (name) => {
        const source = sources.find((entry) => entry.university_name === name);
        if (!source)
          return (
            <article key={name}>
              <h3>{name}</h3>
            </article>
          );
        return (
          <article key={source.university_name} className={statusStyles[`is-${source.state}`]}>
            <span className={styles["public-status-icon"]}>
              {source.state === "current" ? <CheckCircle2 size={20} /> : <Clock3 size={20} />}
            </span>
            <div>
              <h3>{source.university_name}</h3>
              <p>{stateText[source.state]}</p>
            </div>
            <time>
              {source.last_success_at
                ? new Intl.DateTimeFormat("ru-RU", {
                    dateStyle: "medium",
                    timeStyle: "short",
                  }).format(new Date(source.last_success_at))
                : "успешных обновлений ещё не было"}
            </time>
            {source.schedule_url && (
              <a
                href={source.schedule_url}
                target="_blank"
                rel="noreferrer"
                aria-label={`Открыть источник ${source.university_name}`}
              >
                <ExternalLink size={17} />
              </a>
            )}
          </article>
        );
      })}
    </div>
  );
}
