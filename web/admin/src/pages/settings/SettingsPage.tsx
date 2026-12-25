import { useState } from "react";
import { Assistant } from "./assistant/Assistant";
import { Bot, Palette, MessagesSquare } from "lucide-react";
import { BotSettings } from "./BotSettings";
import { AppearanceSettings } from "./AppearanceSettings";
import styles from "./SettingsPage.module.css";

export function SettingsPage({ owner }: { owner: boolean }) {
  const [tab, select] = useState(
    window.location.hash === "#/settings/ai" ? "ai" : owner ? "bots" : "appearance",
  );
  function setTab(next: string) {
    select(next);
    window.history.replaceState(window.history.state, "", next === "ai" ? "#/settings/ai" : "#/settings");
  }
  const bots = tab === "bots";
  return (
    <section className={styles.page}>
      <div className={styles.tabs} role="group" aria-label="Раздел настроек">
        {owner && (
          <button aria-pressed={bots} onClick={() => setTab("bots")}>
            <Bot size={18} />
            Боты
          </button>
        )}
        <button aria-pressed={tab === "appearance"} onClick={() => setTab("appearance")}>
          <Palette size={18} />
          Оформление
        </button>
        <button aria-pressed={tab === "ai"} onClick={() => setTab("ai")}>
          <MessagesSquare size={18} />
          Scheduler AI
        </button>
      </div>
      {owner && (
        <div hidden={!bots}>
          <BotSettings />
        </div>
      )}
      {tab === "appearance" && <AppearanceSettings />}
      {tab === "ai" && <Assistant owner={owner} />}
    </section>
  );
}
