import { personalData } from "./personal.mjs";

const minutesAgo = (n) => new Date(Date.now() - n * 60000).toISOString();

const identity = {
  id: "42",
  name: "@demo_admin",
  role: "owner",
  auth_method: "telegram",
  csrf_token: "demo",
};
const stats = {
  universities: 3,
  lessons: 28416,
  groups: 655,
  users: 1248,
  subscriptions: 1603,
  success_rate: 99.6,
};
const universities = [
  ["ИВГПУ", "Ивановский государственный политехнический университет", "ivgpu", 12640, 269],
  ["ИГХТУ", "Ивановский государственный химико-технологический университет", "isuct", 3856, 143],
  ["ИГЭУ", "Ивановский государственный энергетический университет", "ispu", 11920, 243],
].map(([name, full_name, id, lessons, groups]) => ({
  id,
  name,
  full_name,
  lessons,
  groups,
  is_active: true,
  schedule_url: "https://example.org/" + id,
}));

const sources = universities.map((u, i) => ({
  id: u.id,
  university_id: u.id,
  university_name: u.name,
  university_full_name: u.full_name,
  schedule_url: u.schedule_url,
  adapter_type: u.id,
  lifecycle_status: "active",
  is_enabled: true,
  update_interval: 3600,
  last_run_at: minutesAgo(i * 12 + 3),
  last_success_at: minutesAgo(i * 12 + 3),
  last_published_at: minutesAgo(i * 12 + 3),
  next_run_at: minutesAgo(i * 12 - 57),
  health: "healthy",
  running: false,
  latest_status: "success",
  group_count: u.groups,
  lesson_count: u.lessons,
  latest_records: u.lessons,
  identity_conflicts: [],
  last_error: "",
  consecutive_failures: 0,
  quarantined_count: 0,
  current_snapshot_id: "snapshot-" + u.id,
}));
const logs = Array.from({ length: 12 }, (_, i) => {
  const s = sources[i % sources.length];
  const elapsed = (i % 3) * 12 + 3 + Math.floor(i / 3) * 60;
  return {
    id: String(i),
    data_source_id: s.id,
    university_name: s.university_name,
    status: "success",
    started_at: minutesAgo(elapsed),
    finished_at: minutesAgo(elapsed - 0.1),
    duration_ms: [4680, 2130, 5240][i % 3],
    records_fetched: s.lesson_count,
    error_message: "",
  };
});
const trend = [127890, 196244, 159748, 252032, 218012, 277376, 310738].map((records, i) => ({
  date: minutesAgo((6 - i) * 1440).slice(0, 10),
  records,
  success: 72,
  failed: i === 3 ? 2 : 0,
}));
const groups = ["ИВТ-21", "ХТ-31", "ЭЭ-11", "ПИ-22", "НТ-32", "ТЭ-41"].map((name, i) => ({
  id: "group-" + i,
  name,
  university_id: universities[i % 3].id,
  university_name: universities[i % 3].name,
  timezone: "Europe/Moscow",
  is_active: true,
  source_active: true,
  lesson_count: 3,
  subscription_count: 16 + i,
  default_group_count: 12,
  chat_count: 1,
  override_count: 0,
  created_at: minutesAgo(25000),
  updated_at: minutesAgo(30),
}));
const lessons = groups.flatMap((group) =>
  ["Высшая математика", "Информатика", "Иностранный язык"].map((subject, i) => ({
    id: group.id + "-" + i,
    group_id: group.id,
    group_name: group.name,
    university_id: group.university_id,
    university_name: group.university_name,
    subject,
    type: i === 0 ? "Лекция" : "Практика",
    teacher: ["Павлова Е. А.", "Петров В. И.", "Лебедева А. С."][i],
    room: ["А-203", "Б-105", "А-311"][i],
    day_of_week: 1,
    special_date: null,
    time_start: ["08:00", "09:50", "12:10"][i],
    time_end: ["09:30", "11:20", "13:40"][i],
    week_type: "every",
    subgroup: 0,
    recurrence: {},
    semester_id: "",
    valid_from: null,
    valid_to: null,
    origin: "parsed",
    version: 1,
    deleted: false,
    updated_at: group.updated_at,
  })),
);
const users = groups.map((group, i) => ({
  id: String(42 + i),
  username: ["demo_admin", "demo_teacher", "demo_student", "demo_editor", "demo_group", "demo_guest"][i],
  role: i === 1 ? "teacher" : "student",
  is_admin: i === 0,
  admin_role: i ? "none" : "owner",
  teacher_name: "Павлова Елена Андреевна",
  teacher_university_name: group.university_name,
  default_group_id: group.id,
  default_group_name: group.name,
  default_group_university_name: group.university_name,
  schedule_timezone: "Europe/Moscow",
  bot_blocked: false,
  support_blocked: false,
  subscriptions: i === 1 ? 0 : 1,
  notifications_enabled: true,
  daily_enabled: i % 2 === 0,
  daily_time: "07:00",
  service_updates_consent: i % 2 === 0,
  created_at: group.created_at,
  updated_at: group.updated_at,
}));

const connectors = universities.map(({ id, name, full_name }, i) => ({
  id: "connector-" + id,
  data_source_id: id,
  university_id: id,
  university_name: name,
  display_name: "Расписание " + name,
  integration_mode: "managed_parser",
  parser_id: id,
  description: full_name,
  maintainer_name: "Scheduler",
  maintainer_url: "",
  key_id: "",
  status: "active",
  rate_limit_per_minute: 10,
  max_payload_bytes: 2000000,
  last_seen_at: sources[i].last_run_at,
  last_snapshot_at: sources[i].last_published_at,
  created_at: minutesAgo(25000),
  updated_at: minutesAgo(120),
  created_by: "42",
  quality_policy: {
    allow_empty: false,
    minimum_groups: 1,
    minimum_lessons: 1,
    maximum_group_drop_ratio: 0.2,
    maximum_group_growth_ratio: 0.5,
    maximum_lesson_drop_ratio: 0.2,
    maximum_lesson_growth_ratio: 0.5,
  },
}));
const messages = [
  "Теперь можно менять аудиторию в личном расписании.",
  "Как настроить утренние напоминания",
].map((body, i) => ({
  id: String(i + 1),
  author_id: "42",
  body,
  audience_mode: "all",
  status: i ? "draft" : "completed",
  version: 1,
  created_at: minutesAgo(1800),
  updated_at: minutesAgo(1500),
  sent_at: i ? null : minutesAgo(1500),
  completed_at: i ? null : minutesAgo(1490),
  document: { type: "doc", content: [{ type: "paragraph", content: [{ type: "text", text: body }] }] },
  attachments: [],
  recipients: [],
  counts: i ? {} : { delivered: 782 },
}));
const entries = logs.slice(0, 5).map((log) => ({
  id: log.id,
  time: log.started_at,
  component: "bot",
  module: "parser",
  source: log.data_source_id,
  level: "info",
  message: "Обновлено расписание " + log.university_name,
  fields: { lessons: log.records_fetched },
}));
const lists = {
  groups,
  lessons,
  universities,
  logs,
  users,
  sources,
  connectors,
  "connectors/catalog": [],
  "parser-snapshots": [],
  "support-requests": [
    {
      id: "1",
      user_id: "44",
      username: "demo_student",
      request_type: "update_existing",
      details: "Для группы ЭЭ-11 изменили аудиторию на понедельник. Когда обновится расписание?",
      status: "pending",
      review_note: "",
      created_at: minutesAgo(10),
      updated_at: minutesAgo(10),
    },
  ],
  audit: [
    {
      id: "1",
      actor_id: "42",
      actor_name: identity.name,
      action: "login",
      object_type: "user",
      object_id: "42",
      details: {},
      ip_address: "127.0.0.1",
      created_at: minutesAgo(25),
    },
  ],
};

export function dataFor(path, query) {
  if (path === "ai/overview") {
    return {
      configured: false,
      rights: { stats: true, dictionary: true, examples: true },
      settings: [{ enabled: false, threshold: 100, interval_days: 7 }],
      admins: [{ id: "73", name: "@demo_moderator", examples: true, dictionary: false, stats: true }],
      runs: [{
        id: "demo", status: "failed", reason: "manual", created_at: minutesAgo(25),
        version: "db2f38e371", invalidated: false, active: false,
        metrics: { simple: 617 / 765, combined: 49 / 63, top3: 1, critical: 0 },
      }],
      examples: [{ id: "example", phrase: "сколько сегодня пар", reason: "uncertain" }],
      dictionary: [{ alias: "матан", value: "Математический анализ", kind: "subject" }],
    };
  }
  if (path.startsWith("personal/")) return personalData(path, query, identity);
  const now = minutesAgo(0);
  switch (path) {
    case "auth/config":
      return { access_key_enabled: true };
    case "auth/me":
      return { user: identity };
    case "public-info":
      return {
        ...stats,
        university_names: universities.map((u) => u.name),
        updated_at: now,
        sources: sources.map((s) => ({ ...s, state: "current", secure: true })),
      };
    case "dashboard":
      return {
        stats,
        sources,
        trend,
        universities,
        recent_logs: logs.slice(0, 5),
        operations: {
          status: "healthy",
          database: true,
          sources_total: 3,
          sources_healthy: 3,
          sources_running: 0,
          sources_stale: 0,
          sources_error: 0,
          sources_quarantined: 0,
          sources_disabled: 0,
          pending_notifications: 0,
          failed_notifications: 0,
          pending_outbox: 0,
          failed_outbox: 0,
          pending_connector_runs: 0,
          failed_connector_runs: 0,
          database_bytes: 183000000,
          connector_payload_bytes: 0,
          snapshot_payload_bytes: 14200000,
          oldest_pending_seconds: 0,
          last_successful_parse_at: sources[0].last_success_at,
          checked_at: now,
          daily_worker: {
            last_finished_at: minutesAgo(0.5),
            last_processed: 12,
            last_failures: 0,
            last_error: "",
          },
        },
      };
    case "editor/schedule":
      return {
        group: groups.find((g) => g.id === query.get("group")),
        lessons: lessons.filter((l) => l.group_id === query.get("group")),
        semesters: [],
        deleted_lessons: [],
      };
    case "editor/calendar":
      return { days: [] };
    case "broadcasts":
      return messages.slice(Number(query.get("offset") || 0));
    case "broadcasts/1":
      return messages[0];
    case "broadcasts/2":
      return messages[1];
    case "service-logs":
      return {
        entries: entries.filter(
          (entry) =>
            ["module", "component", "level", "source"].every(
              (key) => !query.get(key) || query.get(key) === entry[key],
            ) && entry.message.toLowerCase().includes((query.get("q") || "").toLowerCase()),
        ),
        components: [{ name: "bot", state: "ok" }],
        modules: ["parser"],
        warnings: [],
        checked_at: now,
      };
  }
  if (!Object.hasOwn(lists, path)) return;
  const items = lists[path].filter(
    (item) =>
      ["university", "group", "status", "source", "type"].every(
        (key) =>
          !query.get(key) ||
          query.get(key) === "all" ||
          (key === "status" && item.is_active
            ? "active"
            : (item[key] ??
              item[key + "_id"] ??
              (key === "type" ? item.request_type : item.data_source_id))) === query.get(key),
      ) &&
      Object.values(item)
        .join(" ")
        .toLowerCase()
        .includes((query.get("q") || "").toLowerCase()),
  );
  if (query.get("order") === "oldest") items.reverse();
  return { items, pagination: { page: 1, page_size: 30, total: items.length } };
}
