import styles from "./ThemeSwitch.module.css";
import { Monitor, Moon, Sun } from "lucide-react";
import type { ThemeController } from "../../app/useTheme";

export function ThemeSwitch({ theme, preference, setPreference }: ThemeController) {
  return (
    <div className={styles["theme-control"]} role="group" aria-label="Оформление">
      <span className={styles["theme-control-caption"]}>
        {preference === "system" ? "Как на устройстве" : "Выбрана вручную"}
      </span>
      <button
        type="button"
        className={styles["theme-switch"]}
        role="switch"
        aria-label="Тёмная тема"
        aria-checked={theme === "dark"}
        title={theme === "dark" ? "Включить светлую тему" : "Включить тёмную тему"}
        onClick={() => setPreference(theme === "dark" ? "light" : "dark")}
      >
        <span className={styles["theme-switch-track"]} aria-hidden="true">
          <Sun size={17} />
          <Moon size={17} />
          <span className={styles["theme-switch-thumb"]} />
        </span>
      </button>
      <button
        type="button"
        className={styles["theme-device-button"]}
        aria-label="Использовать тему устройства"
        aria-pressed={preference === "system"}
        title="Использовать тему устройства"
        onClick={() => setPreference("system")}
      >
        <Monitor size={17} aria-hidden="true" />
      </button>
    </div>
  );
}
