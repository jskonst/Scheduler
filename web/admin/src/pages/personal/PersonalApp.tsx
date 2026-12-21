import { classNames } from "../../../../shared/classNames";
import styles from "./PersonalApp.module.css";
import buttonStyles from "../../ui/button/Button.module.css";
import personalUIStyles from "../../features/personal-shared/PersonalUI.module.css";
import { PersonalCalendar } from "../../features/personal-schedule/PersonalCalendar";
import { useEffect, useState } from "react";
import { CalendarDays, Bell, NotebookPen, ArrowUpRight, Shield, ArrowLeft } from "lucide-react";
import { useTheme } from "../../app/useTheme";
import { useMiniAppViewport } from "../../app/useMiniApp";
import { ThemeSwitch } from "../../ui/theme-switch/ThemeSwitch";
import { LoadingBlock } from "../../ui";
import { login, type Profile } from "../../features/personal-shared/api";

import { NotificationCenter } from "../../features/personal-notifications/NotificationCenter";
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
  const [chosen, setChosen] = useState(() => new URLSearchParams(window.location.search).has("section"));
  const [section, setSection] = useState(
    () => new URLSearchParams(window.location.search).get("section") || "schedule",
  );
  const active = sections.find((entry) => entry.id === section) ?? sections[0];
  const inWorkspace = profile && (!profile.is_admin || chosen);
  useEffect(() => {
    const back = window.Telegram?.WebApp?.BackButton;
    const update = () => {
      if (
        (profile?.is_admin && chosen) ||
        document.querySelector(`.${personalUIStyles["personal-dialog"]}[open]`)
      )
        back?.show();
      else back?.hide();
    };
    const onBack = () => {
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
  }, [chosen, profile?.is_admin]);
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
    <main className={styles["personal-app"]}>
      <header className={styles["personal-header"]}>
        <div className={styles["personal-brand"]}>
          {profile?.is_admin && chosen ? (
            <button
              type="button"
              aria-label="← К выбору сервиса"
              title="К выбору сервиса"
              onClick={() => setChosen(false)}
            >
              <ArrowLeft size={20} />
            </button>
          ) : (
            <a href="/app" aria-label="Scheduler">
              <CalendarDays size={21} />
            </a>
          )}
          <div>
            <small>Scheduler</small>
            {inWorkspace ? <h1>{active.title}</h1> : <strong>Моё расписание</strong>}
          </div>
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
      ) : profile.is_admin && !chosen ? (
        <section className={styles["personal-welcome"]}>
          <p className={personalUIStyles["personal-eyebrow"]}>{profile.name || "Здравствуйте"}</p>
          <h1>Куда перейдём?</h1>
          <div className={styles["personal-destinations"]}>
            <button onClick={() => setChosen(true)}>
              <CalendarDays aria-hidden="true" />
              <strong>Личное расписание</strong>
              <span>Настроить занятия только для себя</span>
              <ArrowUpRight
                className={styles["personal-destination-arrow"]}
                size={20}
                aria-hidden="true"
              />
            </button>
            <a href="/#/editor">
              <Shield aria-hidden="true" />
              <strong>Админка</strong>
              <span>Управлять общим расписанием и сервисом</span>
              <ArrowUpRight
                className={styles["personal-destination-arrow"]}
                size={20}
                aria-hidden="true"
              />
            </a>
          </div>
        </section>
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
    </main>
  );
}
