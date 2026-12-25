import { classNames } from "../../../../shared/classNames";
import styles from "./AppLayout.module.css";
import stateStyles from "../../ui/state/State.module.css";
import buttonStyles from "../../ui/button/Button.module.css";
import { useEffect, useLayoutEffect, useRef, type ReactNode } from "react";
import { installSurfaceLight } from "../../../../shared/surfaceLight";
import {
  Settings2,
  PanelsTopLeft,
  PanelLeftClose,
  PanelLeftOpen,
  Send,
  CalendarDays,
  Database,
  History,
  LayoutDashboard,
  LogOut,
  MessagesSquare,
  RadioTower,
  PlugZap,
  ShieldCheck,
  Users,
} from "lucide-react";
import { useViewState } from "../../shared/hooks/useViewState";
import { AppearanceContext, useAppearance } from "./appearance";
import { CombinedNavigation } from "./CombinedNavigation";
import { QuickNav } from "./QuickNav";
import { LogoMark } from "../../ui";
import type { AdminIdentity, AdminRole } from "../../shared/model";

export type ViewName =
  | "settings"
  | "overview"
  | "editor"
  | "sources"
  | "connectors"
  | "logs"
  | "data"
  | "support"
  | "users"
  | "audit"
  | "broadcasts";

interface NavigationItem {
  id: ViewName;
  label: string;
  icon: typeof LayoutDashboard;
  minimumRole: AdminRole;
}

const sections: Array<{ title: string; items: NavigationItem[] }> = [
  {
    title: "Рабочая область",
    items: [
      { id: "overview", label: "Обзор", icon: LayoutDashboard, minimumRole: "read_only" },
      { id: "data", label: "Расписание", icon: Database, minimumRole: "read_only" },
      { id: "editor", label: "Редактор", icon: CalendarDays, minimumRole: "editor" },
    ],
  },
  {
    title: "Аудитория",
    items: [
      { id: "users", label: "Пользователи", icon: Users, minimumRole: "owner" },
      { id: "support", label: "Обращения", icon: MessagesSquare, minimumRole: "support" },
      { id: "broadcasts", label: "Рассылки", icon: Send, minimumRole: "owner" },
    ],
  },
  {
    title: "Система",
    items: [
      { id: "sources", label: "Источники", icon: RadioTower, minimumRole: "reviewer" },
      { id: "connectors", label: "Интеграции", icon: PlugZap, minimumRole: "operator" },
      { id: "logs", label: "Логи", icon: History, minimumRole: "read_only" },
      { id: "audit", label: "Аудит", icon: ShieldCheck, minimumRole: "operator" },
      { id: "settings", label: "Настройки", icon: Settings2, minimumRole: "read_only" },
    ],
  },
];

const navigation = sections.flatMap((section) => section.items);

const roleLabels: Record<AdminRole, string> = {
  none: "Нет доступа",
  read_only: "Наблюдатель",
  support: "Поддержка",
  editor: "Редактор",
  reviewer: "Ревьюер",
  operator: "Оператор",
  owner: "Владелец",
};

export function canAccessView(view: ViewName, role: AdminRole): boolean {
  const item = navigation.find((entry) => entry.id === view);
  if (!item) return false;
  if (role === "owner") return true;
  if (item.minimumRole === "read_only") return role !== "none";
  const permissions: Partial<Record<AdminRole, AdminRole[]>> = {
    support: ["support"],
    editor: ["editor"],
    reviewer: ["reviewer", "editor"],
    operator: ["operator", "reviewer", "editor", "support"],
  };
  return permissions[role]?.includes(item.minimumRole) ?? false;
}

const pageCopy: Record<ViewName, { title: string; subtitle: string }> = {
  settings: { title: "Настройки", subtitle: "Мессенджеры, оформление и Scheduler AI" },
  broadcasts: {
    title: "Рассылки",
    subtitle: "Обновления сервиса и важные объявления",
  },
  overview: {
    title: "Обзор",
    subtitle: "Состояние сервиса и последние обновления",
  },
  editor: {
    title: "Редактор расписания",
    subtitle: "Ручные изменения поверх данных источников",
  },
  sources: { title: "Источники", subtitle: "Парсеры и интервалы обновления" },
  connectors: {
    title: "Интеграции",
    subtitle: "Управляемые парсеры, JSON pull и внешние поставщики",
  },
  logs: { title: "Логи", subtitle: "Журналы компонентов и запуски парсеров" },
  data: { title: "Справочники", subtitle: "Группы и занятия в базе" },
  support: { title: "Обращения", subtitle: "Горячая линия расписаний" },
  users: { title: "Пользователи", subtitle: "Подписки и права доступа" },
  audit: { title: "Аудит", subtitle: "Административные действия" },
};

export function AppLayout({
  user,
  view,
  onNavigate,
  onLogout,
  themeControl,
  children,
}: {
  user: AdminIdentity;
  view: ViewName;
  onNavigate: (view: ViewName) => void;
  onLogout: () => void;
  themeControl: ReactNode;
  children: ReactNode;
}) {
  const appearance = useAppearance(user.id);
  const { hidden, tabs, dense, reduced } = appearance.value;
  const allowed = (id: ViewName) => canAccessView(id, user.role) && !hidden.includes(id);
  const modules = navigation.filter(
    (item) => canAccessView(item.id, user.role) && item.id !== "overview" && item.id !== "settings",
  );
  const [compact, setCompact] = useViewState("AppLayout:compact", window.innerWidth < 1160);
  const navigationRef = useRef<HTMLElement>(null);
  const shellRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (shellRef.current) return installSurfaceLight(shellRef.current);
  }, []);
  useLayoutEffect(() => {
    const nav = navigationRef.current;
    if (!nav) return;
    const measure = () => {
      const selected = nav.querySelector<HTMLElement>('[aria-current="page"]');
      if (!selected || !selected.offsetHeight) return;
      nav.style.setProperty("--nav-position", `${selected.offsetTop}px`);
      nav.style.setProperty("--nav-height", `${selected.offsetHeight}px`);
      nav.dataset.measured = "true";
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(nav);
    return () => observer.disconnect();
  }, [view, user.role, compact, hidden, dense, tabs]);
  const current = pageCopy[view];
  const groups = sections
    .map((section) => ({
      ...section,
      items: section.items
        .filter((item) => allowed(item.id) || item.id === view)
        .map((item) => ({ ...item, ...pageCopy[item.id] })),
    }))
    .filter((group) => group.items.length > 0);
  const links = groups.flatMap((group) => group.items);

  return (
    <div
      className={styles["app-shell"]}
      ref={shellRef}
      data-combined={tabs}
      data-compact={!tabs && compact}
      data-dense={dense}
      data-reduced={reduced}
    >
      {tabs ? (
        <CombinedNavigation
          groups={groups}
          view={view}
          onNavigate={onNavigate}
          onLogout={onLogout}
          themeControl={themeControl}
          username={user.name}
          role={roleLabels[user.role]}
        />
      ) : (
        <aside className={styles["sidebar"]}>
          <div className={styles.brand}>
            <LogoMark compact={compact} />
            <button
              type="button"
              onClick={() => setCompact(!compact)}
              title={compact ? "Развернуть меню" : "Свернуть меню"}
              aria-expanded={!compact}
              aria-controls="admin-navigation"
            >
              {compact ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
            </button>
          </div>
          <nav
            id="admin-navigation"
            ref={navigationRef}
            className={styles["desktop-nav"]}
            aria-label="Основная навигация"
          >
            <span className={styles["nav-indicator"]} aria-hidden="true" />
            {groups.map((group) => (
              <div key={group.title}>
                <span className={styles["nav-caption"]}>{group.title}</span>
                {group.items.map(({ id, icon: Icon, label }) => (
                  <button
                    key={id}
                    title={compact ? label : undefined}
                    aria-label={label}
                    aria-current={view === id ? "page" : undefined}
                    onClick={() => onNavigate(id)}
                  >
                    <Icon size={18} />
                    <span>{label}</span>
                  </button>
                ))}
              </div>
            ))}
          </nav>
          <div className={styles["sidebar-user"]} title={user.name + " · " + roleLabels[user.role]}>
            <div className={styles["avatar"]}>
              {user.name.replace("@", "").slice(0, 1).toUpperCase()}
            </div>
            <div>
              <strong>{user.name}</strong>
              <span>
                {user.auth_method === "telegram"
                  ? roleLabels[user.role]
                  : `Локальный · ${roleLabels[user.role]}`}
              </span>
            </div>
            <button onClick={onLogout} title="Выйти">
              <LogOut size={17} />
            </button>
          </div>
        </aside>
      )}

      <main className={styles["main-area"]}>
        {tabs ? (
          <h1 className={styles.srTitle}>{current.title}</h1>
        ) : (
          <>
            <header className={styles["topbar"]}>
              <div className={styles["topbar-heading"]} key={view}>
                <span className={styles["mobile-brand"]}>
                  <LogoMark compact />
                </span>
                <h1>{current.title}</h1>
                {import.meta.env.MODE === "demo" && (
                  <span title="Тестовые данные. Изменения не сохраняются">Демо</span>
                )}
              </div>
              <div className={styles["topbar-actions"]}>
                <QuickNav items={links} onNavigate={onNavigate} />
                <a
                  className={styles.services}
                  href="/app"
                  aria-label="К выбору сервиса"
                  title="К выбору сервиса"
                >
                  <PanelsTopLeft size={17} /> <span>К выбору сервиса</span>
                </a>
                {themeControl}
              </div>
            </header>
            <div className={styles["mobile-sections"]}>
              <label htmlFor="mobile-section">Раздел</label>
              <select
                id="mobile-section"
                value={view}
                onChange={(event) => onNavigate(event.target.value as ViewName)}
              >
                {links.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
              <button
                className={classNames(buttonStyles["button"], buttonStyles["button-ghost"])}
                onClick={onLogout}
              >
                Выйти
              </button>
            </div>
          </>
        )}
        <div className={styles["content-area"]}>
          <AppearanceContext.Provider value={{ ...appearance, modules }}>
            {children}
          </AppearanceContext.Provider>
        </div>
      </main>

      <nav className={styles["mobile-nav"]} aria-label="Мобильная навигация">
        {canAccessView("overview", user.role) && (
          <button
            className={view === "overview" ? stateStyles["is-active"] : undefined}
            aria-current={view === "overview" ? "page" : undefined}
            onClick={() => onNavigate("overview")}
          >
            <LayoutDashboard size={20} />
            <span>Обзор</span>
          </button>
        )}
        {allowed("sources") && (
          <button
            className={view === "sources" ? stateStyles["is-active"] : undefined}
            aria-current={view === "sources" ? "page" : undefined}
            onClick={() => onNavigate("sources")}
          >
            <RadioTower size={20} />
            <span>Источники</span>
          </button>
        )}
        {allowed("editor") && (
          <button
            className={classNames(
              styles["mobile-primary"],
              view === "editor" ? stateStyles["is-active"] : undefined,
            )}
            aria-current={view === "editor" ? "page" : undefined}
            onClick={() => onNavigate("editor")}
            aria-label="Редактор"
          >
            <CalendarDays size={24} />
          </button>
        )}
        {allowed("support") && (
          <button
            className={view === "support" ? stateStyles["is-active"] : undefined}
            aria-current={view === "support" ? "page" : undefined}
            onClick={() => onNavigate("support")}
          >
            <MessagesSquare size={20} />
            <span>Заявки</span>
          </button>
        )}
        {allowed("users") && (
          <button
            className={view === "users" ? stateStyles["is-active"] : undefined}
            aria-current={view === "users" ? "page" : undefined}
            onClick={() => onNavigate("users")}
          >
            <Users size={20} />
            <span>Люди</span>
          </button>
        )}
      </nav>
    </div>
  );
}
