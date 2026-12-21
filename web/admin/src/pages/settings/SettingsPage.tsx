import { useState } from "react";
import { Bot, Palette } from "lucide-react";
import { BotSettings } from "./BotSettings";
import { AppearanceSettings } from "./AppearanceSettings";
import styles from "./SettingsPage.module.css";

export function SettingsPage({ owner }: { owner: boolean }) {
  const [bots, setBots] = useState(owner);
  return (
    <section className={styles.page}>
      {owner && (
        <div className={styles.tabs} role="group" aria-label="Раздел настроек">
          <button aria-pressed={bots} onClick={() => setBots(true)}>
            <Bot size={18} />
            Боты
          </button>
          <button aria-pressed={!bots} onClick={() => setBots(false)}>
            <Palette size={18} />
            Оформление
          </button>
        </div>
      )}
      {owner && (
        <div hidden={!bots}>
          <BotSettings />
        </div>
      )}
      {!bots && <AppearanceSettings />}
    </section>
  );
}
