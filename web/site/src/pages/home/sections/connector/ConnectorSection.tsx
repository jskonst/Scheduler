import { useState } from "react";
import { ArrowUpRight, Braces, ChevronRight, CloudUpload, FileJson } from "lucide-react";
import { classNames } from "../../../../../../shared/classNames";
import sectionStyles from "../../../../shared/ui/section/Section.module.css";
import styles from "./ConnectorSection.module.css";

const modes = [
  {
    name: "Управляемый парсер",
    icon: Braces,
    description:
      "Опишите, как читать сайт вуза. Scheduler запустит парсер по расписанию и повторит запросы при сбоях.",
    links: [
      ["Как написать парсер", "blob/master/docs/managed-parsers.md"],
      ["Parser SDK v1", "tree/master/parser/v1"],
      ["Пример ИВГПУ", "tree/master/integrations/ivgpu"],
    ],
  },
  {
    name: "Готовый JSON",
    icon: FileJson,
    description:
      "Опубликуйте расписание в формате Snapshot v1 по открытой HTTPS-ссылке. Сервис сам загрузит и проверит данные.",
    links: [
      ["JSON Schema", "blob/master/docs/schema/schedule-snapshot-v1.json"],
      ["Документация", "blob/master/docs/connector-api.md"],
    ],
  },
  {
    name: "Свой сервер",
    icon: CloudUpload,
    description:
      "Запускайте сбор данных на своей стороне и передавайте подписанные снимки через Connector API.",
    links: [
      ["Внешний Connector API", "blob/master/docs/connector-api.md"],
      ["Go SDK", "tree/master/connector/v1"],
      ["Python SDK", "tree/master/sdk/python"],
    ],
  },
];

export function ConnectorSection({ projectURL }: { projectURL: string }) {
  const [index, setIndex] = useState(0);
  const selected = modes[index];
  return (
    <section className={classNames(sectionStyles["public-section"], styles.connectors)} id="connectors">
      <div className={sectionStyles["public-container"]} data-reveal>
        <div className={sectionStyles["public-section-heading"]}>
          <div>
            <span className={sectionStyles["public-kicker"]}>Разработчикам</span>
            <h2>Подключите свой вуз</h2>
          </div>
          <p>
            Выберите способ передачи данных. Первый снимок проверит администратор. При резких изменениях
            сервис приостановит публикацию до проверки.
          </p>
        </div>
        <div className={styles.resources}>
          <div role="group" aria-label="Способ подключения">
            {modes.map(({ name, icon: Icon }, i) => (
              <button key={name} onClick={() => setIndex(i)} aria-pressed={i === index}>
                <Icon size={20} /> {name} <ChevronRight size={18} />
              </button>
            ))}
          </div>
          <article key={index} aria-live="polite">
            <p>{selected.description}</p>
            <div>
              {selected.links.map(([label, path]) => (
                <a
                  key={path}
                  href={projectURL.replace(/\/$/, "") + "/" + path}
                  target="_blank"
                  rel="noreferrer"
                >
                  {label} <ArrowUpRight size={16} />
                </a>
              ))}
            </div>
          </article>
        </div>
      </div>
    </section>
  );
}
