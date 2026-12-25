const ago = (minutes) => new Date(Date.now() - minutes * 60_000).toISOString();
const settings = {
  enabled: true,
  version: 1,
  auto_training: true,
  threshold: 100,
  interval_days: 7,
  telegram_enabled: true,
  max_enabled: false,
  mini_enabled: true,
  telegram_available: true,
  max_available: false,
};
function model(id, version, time, active, simple, combined) {
  return {
    id,
    version,
    active,
    created_at: ago(time),
    published_at: ago(time - 12),
    reason: "manual",
    status: "verified",
    invalidated: false,
    metrics: { simple, combined, top3: 1, critical: 0, read_only: 523, read_checked: 523 },
  };
}
const runs = [
  model("37", "492e038c76", 120, true, 728 / 765, 58 / 63),
  model("36", "c8905b27d4", 7200, false, 0.951, 0.91),
];
const state = {
  configured: true,
  loaded_version: runs[0].version,
  runs,
  settings: [settings],
  rights: { stats: true, dictionary: true, examples: true },
  admins: [{ id: "73", name: "@demo_moderator", examples: true, dictionary: false, stats: true }],
  examples: [
    { id: "example", phrase: "сколько сегодня пар", reason: "uncertain" },
    { id: "second", phrase: "а завтра когда закончим", reason: "correction" },
  ],
  dictionary: [{ alias: "матан", value: "Математический анализ", kind: "subject" }],
};

export const assistantData = (universities) => ({ ...state, universities });
export const miniEnabled = () => settings.enabled && settings.mini_enabled;

export function manageAssistant(input) {
  const { action, id, value, surface } = input;
  if (action === "toggle" || action === "settings") {
    if (input.version !== settings.version) return;
    if (action === "toggle") {
      if (
        !["all", "telegram", "max", "mini", "auto_training"].includes(surface) ||
        typeof input.enabled !== "boolean"
      )
        return;
      if (surface === "auto_training") settings.auto_training = input.enabled;
      else settings[surface === "all" ? "enabled" : surface + "_enabled"] = input.enabled;
    } else {
      settings.threshold = input.threshold;
      settings.interval_days = input.interval_days;
      if (typeof input.auto_training === "boolean") settings.auto_training = input.auto_training;
    }
    settings.version++;
  } else if (action === "permissions") {
    const admin = state.admins.find((row) => row.id === id);
    if (!admin) return;
    for (const key of ["stats", "examples", "dictionary"]) admin[key] = !!input.rights[key];
  } else if (action === "alias" || action === "remove_alias") {
    state.dictionary = state.dictionary.filter(
      (row) => row.alias !== id || (row.university_id || "") !== (input.university_id || ""),
    );
    if (action === "alias")
      state.dictionary.unshift({ alias: id, value, kind: input.kind, university_id: input.university_id });
  } else if (action === "approve" || action === "reject") {
    const row = state.examples.find((example) => example.id === id);
    if (!row) return;
    if (action === "approve") row.labels = { label: value };
    else state.examples = state.examples.filter((example) => example.id !== id);
  } else if (action === "train") {
    if (runs.some((run) => run.status === "running")) return;
    const run = {
      id: String(Date.now()),
      reason: "manual",
      active: false,
      status: "running",
      created_at: ago(0),
      metrics: {},
    };
    runs.unshift(run);
    setTimeout(
      () =>
        Object.assign(run, {
          status: "verified",
          version: Date.now().toString(16),
          metrics: { simple: 0.956, combined: 0.93, top3: 1, critical: 0 },
        }),
      8000,
    );
  } else {
    const run = runs.find((row) => row.id === id);
    if (!run?.version) return;
    if (action === "compare")
      return [state.loaded_version, run.version].map((version) => ({
        version,
        text: value,
        example: true,
        intent: "schedule",
      }));
    if (!["publish", "rollback"].includes(action)) return;
    runs.forEach((row) => (row.active = row === run));
    run.published_at = ago(0);
    state.loaded_version = run.version;
  }
  return { ok: true };
}
