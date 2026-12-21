import { BookOpen, GraduationCap, Landmark, Users } from "lucide-react";
import { classNames } from "../../../../../../shared/classNames";
import styles from "./StatisticsSection.module.css";
import sectionStyles from "../../../../shared/ui/section/Section.module.css";
import type { PublicInfo } from "../../../../features/public-info/model";
import { Metric } from "../../../../shared/ui/metric/Metric";

interface StatisticsSectionProps {
  info: PublicInfo | null;
  loading: boolean;
}

export function StatisticsSection({ info, loading }: StatisticsSectionProps) {
  return (
    <section className={styles.stats} aria-label="Статистика проекта">
      <div className={classNames(sectionStyles["public-container"], styles.metrics)} data-reveal>
        {!loading && !info ? (
          <p>Статистика временно недоступна.</p>
        ) : (
          <>
            <Metric
              icon={Landmark}
              value={info?.universities}
              label="Подключено вузов"
              loading={loading}
            />
            <Metric icon={Users} value={info?.users} label="Пользователей" loading={loading} />
            <Metric icon={GraduationCap} value={info?.groups} label="Учебных групп" loading={loading} />
            <Metric icon={BookOpen} value={info?.lessons} label="Занятий в базе" loading={loading} />
          </>
        )}
      </div>
    </section>
  );
}
