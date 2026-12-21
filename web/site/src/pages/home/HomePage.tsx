import styles from "./HomePage.module.css";
import { useEffect } from "react";
import { installSurfaceLight } from "../../../../shared/surfaceLight";
import { useReveal } from "../../shared/ui/useReveal";
import { usePublicInfo } from "../../features/public-info/usePublicInfo";
import { projectLinks } from "../../shared/config/project";
import { Footer } from "../../widgets/footer/Footer";
import { Header } from "../../widgets/header/Header";
import { ConnectorSection } from "./sections/connector/ConnectorSection";
import { HeroSection } from "./sections/hero/HeroSection";
import { StatisticsSection } from "./sections/statistics/StatisticsSection";
import { TechnologiesSection } from "./sections/technologies/TechnologiesSection";
import { UniversitiesSection } from "./sections/universities/UniversitiesSection";
import { WorkflowSection } from "./sections/workflow/WorkflowSection";
import { PersonalFeatureSection } from "./sections/personal-feature/PersonalFeatureSection";
import { CallToActionSection } from "./sections/call-to-action/CallToActionSection";

export function HomePage() {
  const reveal = useReveal();
  useEffect(() => {
    if (reveal.current) return installSurfaceLight(reveal.current);
  }, [reveal]);
  const { info, loading } = usePublicInfo();
  const botURL = info?.bot_url || projectLinks.bot;
  const projectURL = info?.project_url || projectLinks.source;

  return (
    <div className={styles["public-site"]} ref={reveal}>
      <Header projectURL={projectURL} />
      <main>
        <HeroSection botURL={botURL} />
        <StatisticsSection info={info} loading={loading} />
        <WorkflowSection botURL={botURL} universities={info?.university_names ?? []} />
        <PersonalFeatureSection botURL={botURL} />
        <UniversitiesSection
          botURL={botURL}
          sources={info?.sources ?? []}
          universities={info?.university_names ?? []}
        />
        <ConnectorSection projectURL={projectURL} />
        <TechnologiesSection />
        <CallToActionSection botURL={botURL} users={info?.users} />
      </main>
      <Footer botURL={botURL} projectURL={projectURL} />
    </div>
  );
}
