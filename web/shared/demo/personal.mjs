const timezone = "Europe/Moscow";
const targets = ["ИВТ-21", "ПИ-22"].map((name, i) => ({
  id: i ? "group-3" : "group-0",
  role: "student",
  name,
  primary: !i,
  university_name: "ИГЭУ",
  timezone,
}));

const subjects = [
  ["Математический анализ", "Соколова А. В.", "А-312", "lecture"],
  ["Алгоритмы и структуры данных", "Кузнецов И. С.", "Б-204", "lab"],
  ["Английский язык", "Орлова Н. В.", "Б-408", "practice"],
  ["Компьютерные сети", "Петров Д. А.", "В-211", "lecture"],
  ["Базы данных", "Морозова Л. Б.", "А-210", "lab"],
  ["Дискретная математика", "Иванов П. С.", "А-315", "seminar"],
];
const times = [
  ["08:30", "10:00"],
  ["10:10", "11:40"],
  ["12:10", "13:40"],
  ["13:50", "15:20"],
];
const shift = (date, offset) =>
  new Date(Date.parse(date + "T12:00:00Z") + 86400000 * offset).toISOString().slice(0, 10);

function dayFor(date, target, today) {
  const offset = ((Math.round((Date.parse(date) - Date.parse(today)) / 86400000) % 7) + 7) % 7;
  const count = [3, 4, 2, 3, 2, 0, 1][offset];
  const lessons = times.slice(0, count).map(([TimeStart, TimeEnd], index) => {
    const [Subject, Teacher, Room, Type] =
      subjects[(offset * 2 + index + (target.primary ? 0 : 3)) % subjects.length];
    const id = (when) => [target.id, when, index].join("-");
    const lesson = { ID: id(date), Subject, Teacher, Room, Type, TimeStart, TimeEnd, Subgroup: 0 };
    const repeats = Array.from({ length: 6 }, (_, i) => shift(date, i * 14)).map((when) => ({
      date: when,
      lesson_id: id(when),
    }));
    return {
      lesson,
      original: lesson,
      cancelled: false,
      changes: [],
      can_repeat: true,
      repeats,
      pattern: "biweekly",
      semester_end: shift(date, 80),
      group_name: target.name,
    };
  });
  return { date, lessons };
}

export function personalData(path, query, identity) {
  const today = new Intl.DateTimeFormat("sv-SE", { timeZone: timezone }).format(new Date());
  const target = targets.find((item) => item.id === query.get("target")) || targets[0];
  switch (path) {
    case "personal/me":
      return { ...identity, is_admin: true, targets };
    case "personal/schedule":
    case "personal/agenda": {
      const start = query.get("from") || today;
      if (!Number.isFinite(Date.parse(start + "T12:00:00Z"))) return;
      return {
        target,
        publication: "demo",
        freshness: { State: "current", LastSuccess: new Date().toISOString() },
        days: Array.from({ length: 7 }, (_, i) => dayFor(shift(start, i), target, today)),
        changes: [],
        patterns: [
          {
            group_id: target.id,
            group_name: target.name,
            semester_id: "demo",
            kind: "biweekly",
            weeks: 16,
            period: 2,
            from: shift(today, -28),
            to: shift(today, 83),
          },
        ],
      };
    }
    case "personal/notes":
      return [
        "Решить задачи 12–16 по интегралам. Разобрать замену переменной.",
        "Загрузить отчёт по лабораторной работе в личный кабинет.",
        "Подготовить короткий рассказ о проекте.",
        "Повторить материал лекции.",
      ].map((body, i) => {
        const { date, lessons } = dayFor(shift(today, i === 3 ? 1 : 0), targets[0], today);
        const basis = lessons[i % 3].lesson;
        return {
          id: "note-" + i,
          version: 1,
          target_id: targets[0].id,
          basis,
          lesson_id: basis.ID,
          lesson_date: date,
          binding: "attached",
          body,
          completed: i === 3,
          due_date: shift(today, 1 + i),
        };
      });
    case "personal/notifications": {
      const date = shift(today, 1);
      return {
        timezone,
        preferences: {
          changes: true,
          daily_enabled: true,
          daily_time: "07:00",
          daily_day_offset: 0,
          daily_weekdays: 127,
          daily_skip_empty: true,
          paused_until: "",
          reminder_enabled: true,
          reminder_minutes: 15,
          quiet_enabled: true,
          quiet_start: "22:00",
          quiet_end: "06:00",
          service_updates: true,
          version: "demo",
        },
        preview: [
          { kind: "daily", date, at: date + "T07:00:00+03:00", label: "Расписание на сегодня" },
          { kind: "reminder", date, at: date + "T08:15:00+03:00", label: subjects[2][0] },
        ],
      };
    }
  }
}
