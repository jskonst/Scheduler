type Rights = { examples: boolean; stats: boolean; dictionary: boolean };
export type Settings = {
  enabled: boolean;
  version: number;
  telegram_enabled: boolean;
  max_enabled: boolean;
  mini_enabled: boolean;
  telegram_available: boolean;
  max_available: boolean;
  threshold: number;
  interval_days: number;
  auto_training: boolean;
};
type Run = {
  id: string;
  status: string;
  reason: string;
  created_at: string;
  version?: string;
  invalidated: boolean;
  published_at?: string;
  active: boolean;
  metrics: Record<string, unknown>;
};
export type Overview = {
  loaded_version?: string;
  rights: Rights;
  configured: boolean;
  settings?: Settings[];
  runs?: Run[];
  admins?: (Rights & { name: string; id: string })[];
  examples?: { id: string; phrase: string; reason: string; labels?: { label: string } }[];
  dictionary?: { alias: string; value: string; kind: string; university_id?: string }[];
  universities?: { id: string; name: string }[];
};
export const roles = { examples: "Проверка примеров", dictionary: "Словари", stats: "Статистика" };
export const labels = {
  "schedule.day": "Расписание",
  "schedule.first": "Начало",
  "schedule.last": "Окончание",
  "schedule.span": "Длительность",
  "schedule.count": "Количество",
  "schedule.gaps": "Окна",
  "schedule.lunch": "Обед",
  "next_lesson.current": "Текущая пара",
  "next_lesson.next": "Следующая пара",
  unknown: "Вне темы",
};
export type Act = (action: string, params?: object) => Promise<void>;
