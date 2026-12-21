import { Braces, Database, ShieldCheck, Waypoints, type LucideIcon } from "lucide-react";

export interface HomeContentGroup {
  title: string;
  icon: LucideIcon;
  items: string[];
}

export const technologyGroups: HomeContentGroup[] = [
  {
    title: "Сервис и парсеры",
    icon: Braces,
    items: ["Go", "Parser SDK v1", "Telegram Bot API", "HTML/JSON-парсеры"],
  },
  {
    title: "Данные",
    icon: Database,
    items: ["PostgreSQL 16", "Миграции", "Очереди уведомлений", "Снимки расписаний"],
  },
  {
    title: "Веб-приложение",
    icon: Waypoints,
    items: ["React 19", "TypeScript", "Vite", "Mini App"],
  },
  {
    title: "Эксплуатация",
    icon: ShieldCheck,
    items: ["Docker Compose", "Health checks", "Prometheus", "Аудит действий"],
  },
];
