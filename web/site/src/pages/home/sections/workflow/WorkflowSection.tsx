import { useState } from "react";
import { ArrowUpRight, CheckCheck, RotateCcw, Check } from "lucide-react";
import { SchedulerMark } from "../../../../../../shared/brand/SchedulerMark";
import { classNames } from "../../../../../../shared/classNames";
import sectionStyles from "../../../../shared/ui/section/Section.module.css";
import styles from "./WorkflowSection.module.css";

export function WorkflowSection({ botURL, universities }: { botURL: string; universities: string[] }) {
  const [answers, setAnswers] = useState<string[]>([]);
  const teacher = answers[0] === "Преподаватель";
  const steps = [
    {
      title: "Роль",
      prompt: "Привет! Я подскажу, когда и где пройдут пары. Вы учитесь или преподаёте?",
      options: ["Студент", "Преподаватель"],
    },
    {
      title: "Университет",
      prompt: "Выберите ваш вуз",
      options: universities.length ? universities.slice(0, 3) : ["Учебный вуз"],
    },
    {
      title: teacher ? "Преподаватель" : "Группа",
      prompt: teacher ? "Подтвердите ФИО" : "Выберите группу",
      options: teacher ? ["Павлова Елена Андреевна"] : ["ИВТ-21", "ПИ-22"],
    },
    {
      title: "Уведомления",
      prompt: "Во сколько присылать расписание?",
      options: ["06:00", "07:00", "08:00", "Позже"],
    },
  ];
  const current = steps[answers.length];
  const time = answers[3];
  return (
    <section className={sectionStyles["public-section"]} id="how-it-works">
      <div className={classNames(sectionStyles["public-container"], styles.layout)} data-reveal>
        <div>
          <span className={sectionStyles["public-kicker"]}>Как это работает</span>
          <h2>Первый диалог с ботом</h2>
          <p>
            Пройдите настройку на примере. В боте вы сможете найти расписание по группе или фамилии и
            выбрать любое время для уведомлений.
          </p>
          <ol className={styles.steps}>
            {steps.map(({ title }, i) => (
              <li key={i}>
                <button
                  disabled={i > answers.length}
                  aria-current={i === answers.length ? "step" : undefined}
                  onClick={() => setAnswers(answers.slice(0, i))}
                >
                  <span>{i < answers.length ? <Check size={14} /> : "0" + (i + 1)}</span> {title}
                </button>
              </li>
            ))}
          </ol>
        </div>
        <div className={styles.dialog} data-surface-light>
          <header>
            <div className={styles.mark} aria-hidden="true">
              <SchedulerMark size={26} />
            </div>
            <strong>Scheduler</strong> Пример
            <button onClick={() => setAnswers([])} aria-label="Начать пример заново">
              <RotateCcw size={17} />
            </button>
          </header>
          <div className={styles.progress} aria-hidden="true">
            <i style={{ transform: "scaleX(" + answers.length / steps.length + ")" }} />
          </div>
          <div className={styles.chat} aria-live="polite">
            <div className={styles.replies}>
              {answers.map((answer, i) => (
                <button
                  key={answer}
                  onClick={() => setAnswers(answers.slice(0, i))}
                  aria-label={"Изменить ответ " + answer}
                >
                  {answer}
                  <CheckCheck size={15} />
                </button>
              ))}
            </div>
            <div key={answers.length} className={styles.question}>
              {current?.prompt ??
                (time === "Позже"
                  ? "Готово! Расписание доступно по запросу."
                  : "Готово! Буду отправлять расписание каждый день в " + time + ".")}
            </div>
            <div className={styles.options}>
              {current ? (
                current.options.map((option) => (
                  <button
                    key={option}
                    aria-label={"Выбрать вариант " + option}
                    onClick={() => setAnswers([...answers, option])}
                  >
                    {option}
                  </button>
                ))
              ) : (
                <a href={botURL} target="_blank" rel="noreferrer">
                  Перейти в Telegram <ArrowUpRight size={17} />
                </a>
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
