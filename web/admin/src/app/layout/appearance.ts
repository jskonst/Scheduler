import { createContext, useContext, useLayoutEffect, useState } from "react";
import type { ViewName } from "./AppLayout";

interface Appearance {
  accent: string;
  tabs: boolean;
  dense: boolean;
  reduced: boolean;
  hidden: ViewName[];
}
export const defaults: Appearance = {
  accent: "",
  tabs: import.meta.env.MODE === "demo",
  dense: false,
  reduced: false,
  hidden: [],
};
export const defaultAccent = "#6745ce";

function read(key: string): Appearance {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? "{}");
    return {
      accent: /^#[0-9a-f]{6}$/i.test(saved.accent) ? saved.accent : "",
      tabs: typeof saved.tabs === "boolean" ? saved.tabs : defaults.tabs,
      dense: saved.dense === true,
      reduced: saved.reduced === true,
      hidden: Array.isArray(saved.hidden)
        ? saved.hidden.filter(
            (id: unknown) => typeof id === "string" && id !== "settings" && id !== "overview",
          )
        : [],
    };
  } catch {
    return defaults;
  }
}

export function channels(hex: string) {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
}

function contrast(hex: string, dark: boolean) {
  const rgb = channels(hex);
  for (let step = 0; step <= 100; step++) {
    const adjusted = rgb.map((v) => Math.round(v + (((dark ? 255 : 0) - v) * step) / 100));
    const [r, g, b] = adjusted
      .map((v) => v / 255)
      .map((v) => (v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4)));
    const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    if (dark ? luminance >= 0.48 : luminance <= 0.117) return "rgb(" + adjusted.join(",") + ")";
  }
  return hex;
}

function applyAccent(hex: string) {
  const root = document.documentElement;
  const dark = root.dataset.theme === "dark";
  const color = contrast(hex, dark);
  const values: Record<string, string> = {
    "--chosen-accent": hex,
    "--olive": color,
    "--olive-dark": color,
    "--olive-soft": "color-mix(in srgb, " + color + " 11%, var(--surface))",
    "--on-accent": dark ? "#121217" : "#ffffff",
    "--accent-border": "color-mix(in srgb, " + color + " 44%, var(--surface))",
    "--hover-border": color,
    "--focus-ring": "color-mix(in srgb, " + color + " 30%, transparent)",
    "--surface-light": "color-mix(in srgb, " + hex + " 10%, transparent)",
    "--feature-accent": contrast(hex, false),
  };
  for (const [key, value] of Object.entries(values)) root.style.setProperty(key, value);
  return () => Object.keys(values).forEach((key) => root.style.removeProperty(key));
}

export function useAppearance(id: string) {
  const key = "scheduler:appearance:" + id;
  const [value, setValue] = useState(() => read(key));
  const [localOnly, setLocalOnly] = useState(false);
  function update(change: Partial<Appearance>) {
    const next = { ...value, ...change };
    setValue(next);
    try {
      localStorage.setItem(key, JSON.stringify(next));
      setLocalOnly(false);
    } catch {
      setLocalOnly(true);
    }
  }
  useLayoutEffect(() => {
    if (!value.accent) return;
    const cleanup = applyAccent(value.accent);
    const observer = new MutationObserver(() => applyAccent(value.accent));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => {
      observer.disconnect();
      cleanup();
    };
  }, [value.accent]);
  return { value, update, localOnly };
}
interface NavigationModule {
  id: ViewName;
  label: string;
}
export const AppearanceContext = createContext<
  (ReturnType<typeof useAppearance> & { modules: NavigationModule[] }) | null
>(null);
export function usePreferences() {
  const prefs = useContext(AppearanceContext);
  if (!prefs) throw Error("Missing appearance provider");
  return prefs;
}
