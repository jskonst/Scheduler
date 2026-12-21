import { classNames } from "../../../../../../shared/classNames";
import sectionStyles from "../../../../shared/ui/section/Section.module.css";
import styles from "./UniversitiesSection.module.css";
import linkStyles from "../../../../shared/ui/link/Link.module.css";
import { StatusSection } from "../status/StatusSection";
import type { PublicSourceStatus } from "../../../../features/public-info/model";
import { ArrowUpRight } from "lucide-react";
export function UniversitiesSection({
  botURL,
  universities,
  sources,
}: {
  botURL: string;
  universities: string[];
  sources: PublicSourceStatus[];
}) {
  return (
    <section
      className={classNames(sectionStyles["public-section"], styles["public-universities"])}
      id="universities"
    >
      <div
        className={classNames(sectionStyles["public-container"], styles["public-universities-grid"])}
        data-reveal
      >
        <div>
          <span className={sectionStyles["public-kicker"]}>Доступные вузы</span>
          <h2>
            Ваш вуз.
            <br />
            Ваше расписание.
          </h2>
          <p>
            Расписание загружается из официальных источников. Доступные группы и преподавателей можно
            найти в боте.
          </p>
          <a className={linkStyles["public-text-link"]} href={botURL} target="_blank" rel="noreferrer">
            Найти своё расписание <ArrowUpRight size={17} />
          </a>
        </div>
        <div className={styles["public-university-list"]}>
          <StatusSection sources={sources} universities={universities} />
          <p>Нет вашего вуза? Предложите его через раздел «Горячая линия» в боте.</p>
        </div>
      </div>
    </section>
  );
}
