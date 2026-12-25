import { Chat } from "../../features/personal-ai/Chat";
import { SchedulerMark } from "../../../../shared/brand/SchedulerMark";
import { classNames } from "../../../../shared/classNames";
import styles from "./PersonalApp.module.css";
import buttonStyles from "../../ui/button/Button.module.css";
import personalUIStyles from "../../features/personal-shared/PersonalUI.module.css";
import { PersonalCalendar } from "../../features/personal-schedule/PersonalCalendar";
import { useEffect, useState } from "react";
import { CalendarDays, Bell, NotebookPen, ArrowLeft } from "lucide-react";
import { useTheme } from "../../app/useTheme";
import { useMiniAppViewport } from "../../app/useMiniApp";
import { ThemeSwitch } from "../../ui/theme-switch/ThemeSwitch";
import { LoadingBlock } from "../../ui";
import { login, type Profile } from "../../features/personal-shared/api";

import { NotificationCenter } from "../../features/personal-notifications/NotificationCenter";
import { ServicePicker } from "./service-picker/ServicePicker";
import { Notes } from "../../features/personal-notes/Notes";

const sections = [
  { id: "schedule", label: "Расписание", title: "Ваш день", Icon: CalendarDays },
  { id: "notes", label: "Заметки", title: "Ваши заметки", Icon: NotebookPen },
  { id: "notifications", label: "Уведомления", title: "Уведомления", Icon: Bell },
];

export default function PersonalApp() {
  const theme = useTheme();
  useMiniAppViewport();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [chosen, setChosen] = useState(() =>
    new URLSearchParams(window.location.search).has("section"),
  );
  const [section, setSection] = useState(
    () => new URLSearchParams(window.location.search).get("section") || "schedule",
  );
  const active = sections.find((entry) => entry.id === section) ?? sections[0];
  const choosing = profile?.is_admin && !chosen;
  const showBack = profile?.is_admin && chosen;
  const inWorkspace = profile && (!profile.is_admin || chosen);
  useEffect(() => {
    const back = window.Telegram?.WebApp?.BackButton;
    const update = () => {
      if (
        document.querySelector("[data-ai-open]") ||
        showBack ||
        document.querySelector(`.${personalUIStyles["personal-dialog"]}[open]`)
      )
        back?.show();
      else back?.hide();
    };
    const onBack = () => {
      if (document.querySelector("[data-ai-open]")) {
        window.dispatchEvent(new Event("scheduler:close-ai"));
        return;
      }
      const dialog = document.querySelector<HTMLDialogElement>(
        `.${personalUIStyles["personal-dialog"]}[open]`,
      );
      if (dialog) dialog.dispatchEvent(new Event("cancel", { cancelable: true }));
      else setChosen(false);
    };
    update();
    back?.onClick(onBack);
    window.addEventListener("scheduler:dialog-state", update);
    return () => {
      back?.offClick(onBack);
      window.removeEventListener("scheduler:dialog-state", update);
    };
  }, [showBack]);
  useEffect(() => {
    let active = true;
    window.Telegram?.WebApp?.ready?.();
    window.Telegram?.WebApp?.expand?.();
    void login()
      .then((result) => {
        if (active) {
          setProfile(result);
          setError("");
        }
      })
      .catch((caught) => {
        if (active) setError(caught instanceof Error ? caught.message : "Не удалось войти");
      });
    return () => {
      active = false;
    };
  }, [attempt]);
  return (
    <main className={styles["personal-app"]} data-choosing={choosing || undefined}>
      <header className={styles["personal-header"]}>
        <div className={styles["personal-brand"]}>
          {!inWorkspace ? (
            <SchedulerMark />
          ) : showBack ? (
            <>
              <button
                type="button"
                aria-label="← К выбору сервиса"
                title="К выбору сервиса"
                onClick={() => setChosen(false)}
              >
                <ArrowLeft size={20} />
              </button>
              <SchedulerMark size={32} />
            </>
          ) : (
            <a href="/app" aria-label="Scheduler">
              <SchedulerMark size={29} />
            </a>
          )}
          {inWorkspace ? (
            <div>
              <small>Scheduler</small>
              <h1>{active.title}</h1>
            </div>
          ) : (
            <strong>Scheduler</strong>
          )}
        </div>
        {inWorkspace && (
          <nav
            className={styles["personal-tabs"]}
            aria-label="Личное расписание"
            data-section={active.id}
          >
            {sections.map(({ id, label, Icon }) => (
              <button
                key={id}
                aria-current={active.id === id ? "page" : undefined}
                onClick={() => {
                  if (active.id !== id) setSection(id);
                  window.scrollTo({ top: 0, behavior: "instant" });
                }}
              >
                <Icon size={18} />
                <span>{label}</span>
              </button>
            ))}
          </nav>
        )}
        <ThemeSwitch {...theme} />
      </header>
      {!profile ? (
        <section className={styles["personal-welcome"]}>
          <h1>Расписание под ваш день</h1>
          <p>{error || "Открываем ваш профиль…"}</p>
          {!error && <LoadingBlock rows={2} />}
          {error && (
            <button
              className={classNames(buttonStyles["button"], buttonStyles["button-primary"])}
              onClick={() => setAttempt((value) => value + 1)}
            >
              Повторить вход
            </button>
          )}
        </section>
      ) : choosing ? (
        <ServicePicker onPersonal={() => setChosen(true)} />
      ) : (
        <div key={active.id} className={styles["personal-workspace"]}>
          {section === "notifications" ? (
            <NotificationCenter />
          ) : section === "notes" ? (
            <Notes targets={profile.targets} />
          ) : (
            <PersonalCalendar profile={profile} />
          )}
        </div>
      )}
      {profile && inWorkspace && <Chat profile={profile} update={setProfile} />}
    </main>
  );
}
