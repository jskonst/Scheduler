import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { ChevronDown, LogOut, PanelsTopLeft, Settings2, type LayoutDashboard } from "lucide-react";
import { LogoMark } from "../../ui";
import { QuickNav } from "./QuickNav";
import type { ViewName } from "./AppLayout";
import styles from "./CombinedNavigation.module.css";

interface Link {
  id: ViewName;
  title: string;
  label: string;
  subtitle: string;
  icon: typeof LayoutDashboard;
}
interface Props {
  groups: { title: string; items: Link[] }[];
  view: ViewName;
  onNavigate: (view: ViewName) => void;
  onLogout: () => void;
  themeControl: ReactNode;
  username: string;
  role: string;
}

function subscribe(listener: () => void) {
  window.addEventListener("resize", listener);
  return () => window.removeEventListener("resize", listener);
}
function capacity() {
  const width = window.innerWidth;
  if (width >= 1750) return 9;
  if (width >= 1470) return 7;
  if (width >= 1290) return 6;
  if (width >= 1024) return 5;
  if (width > 820) return 4;
  if (width > 650) return 5;
  if (width >= 515) return 4;
  if (width >= 405) return 3;
  return 2;
}

export function CombinedNavigation({
  groups,
  view,
  onNavigate,
  onLogout,
  themeControl,
  username,
  role,
}: Props) {
  const count = useSyncExternalStore(subscribe, capacity);
  const [open, setOpen] = useState<"profile" | "more" | null>(null);
  const header = useRef<HTMLElement>(null);
  const navigation = useRef<HTMLElement>(null);
  const active = useRef<HTMLButtonElement>(null);
  const more = useRef<HTMLButtonElement>(null);
  const profile = useRef<HTMLButtonElement>(null);
  const links = groups.flatMap((group) => group.items);
  const top = links.slice(0, count);
  const current = links.find((item) => item.id === view);
  if (current && !top.includes(current)) top[top.length - 1] = current;
  const extra = links.filter((link) => !top.includes(link));
  function go(next: ViewName) {
    setOpen(null);
    onNavigate(next);
  }
  useLayoutEffect(() => {
    const nav = navigation.current;
    const button = active.current;
    if (!nav || !button) return;
    const reveal = () => {
      if (!nav.clientHeight) return;
      const top = button.offsetTop;
      if (top < nav.scrollTop || top + button.offsetHeight > nav.scrollTop + nav.clientHeight) {
        nav.scrollTop = top - (nav.clientHeight - button.offsetHeight) / 2;
      }
    };
    reveal();
    const observer = new ResizeObserver(reveal);
    observer.observe(nav);
    return () => observer.disconnect();
  }, [view, groups]);
  useEffect(() => {
    if (!open) return;
    function dismiss(event: Event) {
      if (
        !(event.target instanceof Node) ||
        !header.current?.querySelector("[data-expanded=true]")?.contains(event.target)
      )
        setOpen(null);
    }
    function escape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(null);
        const trigger = open === "more" ? more : profile;
        trigger.current?.focus();
      }
    }
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);
  return (
    <>
      <header className={styles.header} ref={header}>
        <button className={styles.brand} aria-label="Scheduler — обзор" onClick={() => go("overview")}>
          <LogoMark compact />
          <strong>Scheduler</strong>
          {import.meta.env.MODE === "demo" && <small>Демо</small>}
        </button>
        <nav className={styles.top} aria-label="Верхняя навигация">
          {top.map(({ id, label }) => (
            <button key={id} onClick={() => go(id)} aria-current={id === view ? "page" : undefined}>
              {label}
            </button>
          ))}
          {!!extra.length && (
            <div className={styles.group} data-expanded={open === "more"}>
              <button
                ref={more}
                aria-expanded={open === "more"}
                onClick={() => setOpen(open === "more" ? null : "more")}
              >
                Ещё
                <ChevronDown size={14} />
              </button>
              {open === "more" && (
                <div className={styles.popover}>
                  {extra.map(({ id, label, icon: Icon }) => (
                    <button key={id} onClick={() => go(id)}>
                      <Icon size={17} />
                      {label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </nav>
        <div className={styles.tools}>
          <div className={styles.shortcuts}>
            <QuickNav items={links} onNavigate={go} />
            <a href="/app" aria-label="К выбору сервиса" title="К выбору сервиса">
              <PanelsTopLeft size={18} />
            </a>
          </div>
          <div className={styles.group} data-expanded={open === "profile"}>
            <button
              className={styles.profile}
              ref={profile}
              aria-label={"Профиль " + username}
              aria-expanded={open === "profile"}
              onClick={() => setOpen(open === "profile" ? null : "profile")}
            >
              <span className={styles.avatar}>
                {username.replace("@", "").slice(0, 1).toUpperCase()}
              </span>
              <span>
                <strong>{username}</strong>
                <small>{role}</small>
              </span>
              <ChevronDown size={16} />
            </button>
            {open === "profile" && (
              <div className={styles.popover}>
                <div className={styles.identity}>
                  {username}
                  <small>{role}</small>
                </div>
                <div className={styles.mobileTheme}>{themeControl}</div>
                <button onClick={() => go("settings")}>
                  <Settings2 size={17} />
                  Настройки
                </button>
                <button onClick={onLogout}>
                  <LogOut size={17} />
                  Выйти
                </button>
              </div>
            )}
          </div>
        </div>
      </header>
      <aside className={styles.rail}>
        <div className={styles.theme}>{themeControl}</div>
        <nav ref={navigation} className={styles.icons} aria-label="Основная навигация">
          {groups.map(({ title, items }) => (
            <div key={title} className={styles.iconGroup} role="group" aria-label={title}>
              {items.map(({ id, label, icon: Icon }) => (
                <button
                  key={id}
                  ref={id === view ? active : undefined}
                  title={label}
                  aria-label={label}
                  onClick={() => go(id)}
                  aria-current={view === id ? "page" : undefined}
                >
                  <Icon size={19} />
                </button>
              ))}
            </div>
          ))}
        </nav>
        <button className={styles.logout} title="Выйти" aria-label="Выйти" onClick={onLogout}>
          <LogOut size={18} />
        </button>
      </aside>
    </>
  );
}
