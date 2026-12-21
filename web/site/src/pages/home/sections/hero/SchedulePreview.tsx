import { useState } from "react";
import { Bell, ChevronLeft, ChevronRight, MapPin, PencilLine, Check } from "lucide-react";
import { PreviewEditor, type Edit, type Sample } from "./preview-editor/PreviewEditor";
import styles from "./SchedulePreview.module.css";

const days = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница"];
const slots = [
  ["08:00", "09:30", "Лекция"],
  ["09:50", "11:20", "Практика"],
  ["12:10", "13:40", "Лабораторная"],
];
const student = [
  ["Высшая математика", "А-203", "Павлова Е. А."],
  ["Иностранный язык", "Б-401", "Смирнов А. В."],
  ["Программирование", "А-312", "Орлова Н. В."],
  ["Физика", "В-204", "Соколов А. П."],
  ["Информатика", "Б-110", "Орлова Н. В."],
];
const teacher = [
  ["Высшая математика", "А-203", "ИВТ-21, ИВТ-22"],
  ["Математический анализ", "А-102", "ПИ-11"],
  ["Теория вероятностей", "Б-315", "ИВТ-31"],
  ["Линейная алгебра", "Б-201", "ПИ-21"],
  ["Дискретная математика", "А-210", "ИВТ-22"],
];

export function SchedulePreview() {
  const [teaching, setTeaching] = useState(false);
  const [day, setDay] = useState(0);
  const [daily, setDaily] = useState(true);
  const [edits, setEdits] = useState<Record<string, Edit | undefined>>({});
  const [editing, setEditing] = useState<{ key: string; source: HTMLButtonElement; sample: Sample }>();
  const subjects = teaching ? teacher : student;
  return (
    <div className={styles["public-hero-product"]} aria-label="Пример расписания" data-surface-light>
      <div className={styles.roles} data-teaching={teaching} role="group" aria-label="Пример для роли">
        <button aria-pressed={!teaching} onClick={() => setTeaching(false)}>
          Студент
        </button>
        <button aria-pressed={teaching} onClick={() => setTeaching(true)}>
          Преподаватель
        </button>
      </div>
      <div className={styles.date}>
        <div key={day} aria-live="polite">
          <strong>{days[day]}</strong>
          <span>{teaching ? "Павлова Елена Андреевна" : "Группа ИВТ-21"}</span>
        </div>
        <button
          aria-label="Предыдущий день"
          onClick={() => setDay((day + days.length - 1) % days.length)}
        >
          <ChevronLeft size={18} />
        </button>
        <button aria-label="Следующий день" onClick={() => setDay((day + 1) % days.length)}>
          <ChevronRight size={18} />
        </button>
      </div>
      <div key={Number(teaching) + "-" + day} className={styles.lessons}>
        {slots.map(([start, end, type], index) => {
          const [subject, room, name] = subjects[(day + index) % subjects.length];
          const key = [teaching, day, index].join("-");
          const edit = edits[key];
          const sample = { subject, day: days[day], time: start + " — " + end, room, name, teaching };
          return (
            <article key={start} data-edited={!!edit} data-cancelled={edit?.cancelled}>
              <div>
                <time>{start}</time>
                <small>{end}</small>
              </div>
              <div>
                <span>{edit?.cancelled ? "Отменено для вас" : type}</span>
                <h3>{subject}</h3>
                <small>
                  <MapPin size={13} />
                  <span>
                    {edit?.room ?? room} · {edit?.name ?? name}
                  </span>
                </small>
              </div>
              <button
                type="button"
                className={styles.edit}
                aria-haspopup="dialog"
                aria-label={"Изменить занятие «" + subject + "»"}
                title="Попробовать личную правку"
                onClick={(event) => setEditing({ key, source: event.currentTarget, sample })}
              >
                {edit ? <Check size={16} /> : <PencilLine size={16} />}
              </button>
            </article>
          );
        })}
      </div>
      <button
        className={styles.reminder}
        role="switch"
        aria-checked={daily}
        onClick={() => setDaily(!daily)}
      >
        <Bell size={17} /> Каждый день в 07:00 <i />
      </button>
      {editing && (
        <PreviewEditor
          sample={editing.sample}
          source={editing.source}
          edit={edits[editing.key]}
          onClose={() => setEditing(undefined)}
          onApply={(value) => {
            setEdits((prev) => ({ ...prev, [editing.key]: value }));
            setEditing(undefined);
          }}
        />
      )}
    </div>
  );
}
