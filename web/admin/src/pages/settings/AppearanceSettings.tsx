import { RotateCcw } from "lucide-react";
import { channels, defaultAccent, defaults, usePreferences } from "../../app/layout/appearance";
import styles from "./SettingsPage.module.css";

const options = [
  [
    "tabs",
    "Боковая панель и вкладки в шапке",
    "Показывать иконки слева и вкладки сверху. Активный раздел выделяется в обеих панелях.",
  ],
  ["dense", "Компактная компоновка", "Уменьшить отступы и высоту пунктов меню на компьютере."],
  ["reduced", "Минимум движения", "Отключить анимации в рабочей области."],
] as const;
const presets = ["#6745ce", "#a22b6a", "#cf5123", "#1e825b", "#077679", "#444455"];

export function AppearanceSettings() {
  const { value, update, modules, localOnly } = usePreferences();
  const { hidden } = value;
  const color = value.accent || defaultAccent;
  const rgb = channels(color);
  return (
    <div className={styles.grid}>
      <div className={styles.rail}>
        <h2>Рабочее место</h2>
        <p>
          {localOnly
            ? "Браузер запретил сохранение. Выбор действует до закрытия страницы."
            : "Изменения видны сразу и сохраняются для вашего профиля в этом браузере."}
        </p>
        <button className={styles.secondary} onClick={() => update(defaults)}>
          <RotateCcw size={16} />
          Вернуть исходный вид
        </button>
      </div>
      <div className={styles.stack}>
        <div className={styles.panel}>
          <h3>Акцентный цвет</h3>
          <div className={styles.colors}>
            <label className={styles.picker} style={{ background: color }}>
              <input
                aria-label="Акцентный цвет"
                type="color"
                value={color}
                onChange={(event) => update({ accent: event.target.value })}
              />
            </label>
            {rgb.map((v, i) => (
              <label key={i}>
                {["R", "G", "B"][i]}
                <input
                  aria-label={["R", "G", "B"][i]}
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={255}
                  value={v}
                  onFocus={(e) => e.target.select()}
                  onChange={(e) => {
                    const next = rgb.map((before, j) =>
                      i === j ? Math.max(0, Math.min(255, Math.round(Number(e.target.value)))) : before,
                    );
                    update({ accent: "#" + next.map((n) => n.toString(16).padStart(2, "0")).join("") });
                  }}
                />
              </label>
            ))}
          </div>
          <div className={styles.presets}>
            {presets.map((hex) => (
              <button
                key={hex}
                style={{ background: hex }}
                aria-label={"Цвет " + hex}
                aria-pressed={color === hex}
                onClick={() => update({ accent: hex === defaultAccent ? "" : hex })}
              />
            ))}
            <code>{color.toUpperCase()}</code>
          </div>
          <p>Оттенки текста и кнопок подстраиваются под контраст светлой и тёмной темы.</p>
        </div>
        <div className={styles.panel}>
          <h3>Навигация и движение</h3>
          {options.map(([id, title, description]) => (
            <label key={id} className={styles.row}>
              <span>
                <strong>{title}</strong>
                <small>{description}</small>
              </span>
              <input
                className={styles.toggle}
                type="checkbox"
                checked={value[id]}
                onChange={(e) => update({ [id]: e.target.checked })}
              />
            </label>
          ))}
        </div>
        <div className={styles.panel}>
          <h3>Видимость модулей</h3>
          <p>
            Выберите, что показывать в меню и быстром поиске. Права доступа и прямые ссылки сохраняются.
          </p>
          <div className={styles.modules}>
            {modules.map(({ id, label }) => (
              <label key={id} className={styles.option}>
                <input
                  type="checkbox"
                  checked={!hidden.includes(id)}
                  onChange={(e) =>
                    update({
                      hidden: e.target.checked ? hidden.filter((view) => view !== id) : [...hidden, id],
                    })
                  }
                />
                {label}
              </label>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
