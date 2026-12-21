import { classNames } from "../../../../shared/classNames";
import styles from "./Header.module.css";
import sectionStyles from "../../shared/ui/section/Section.module.css";
import statusStyles from "../../shared/ui/status/Status.module.css";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Github, Menu, X } from "lucide-react";
import { ProjectMark } from "../../shared/ui/project-mark/ProjectMark";

const navigation = [
  { id: "about", label: "О проекте" },
  { id: "how-it-works", label: "Как работает" },
  { id: "personal", label: "Личные правки" },
  { id: "universities", label: "Вузы" },
  { id: "connectors", label: "Разработчикам" },
];

interface HeaderProps {
  projectURL: string;
}

export function Header({ projectURL }: HeaderProps) {
  const [menuOpen, setMenuOpen] = useState(false);
  const links = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const [activeSection, setActiveSection] = useState("about");
  useLayoutEffect(() => {
    const group = links.current;
    if (!group) return;
    const place = () => {
      const current = group.querySelector<HTMLElement>("[aria-current]");
      if (!current) return;
      group.style.setProperty("--current-x", current.offsetLeft + "px");
      group.style.setProperty("--current-width", current.offsetWidth + "px");
    };
    place();
    const observer = new ResizeObserver(place);
    observer.observe(group);
    return () => observer.disconnect();
  }, [activeSection]);
  useEffect(() => {
    if (!("IntersectionObserver" in window)) return;
    const visible = new Map<string, Element>();
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) visible.set(entry.target.id, entry.target);
          else visible.delete(entry.target.id);
        });
        const closest = [...visible.values()].sort(
          (a, b) =>
            Math.abs(a.getBoundingClientRect().top - 80) - Math.abs(b.getBoundingClientRect().top - 80),
        )[0];
        if (closest) setActiveSection(closest.id);
      },
      { rootMargin: "-76px 0px -55% 0px", threshold: 0 },
    );
    navigation.forEach(({ id }) => {
      const section = document.getElementById(id);
      if (section) observer.observe(section);
    });
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    const desktop = window.matchMedia("(min-width: 761px)");
    const closeOnDesktop = () => {
      if (desktop.matches) setMenuOpen(false);
    };
    desktop.addEventListener("change", closeOnDesktop);
    return () => desktop.removeEventListener("change", closeOnDesktop);
  }, []);
  useEffect(() => {
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && menuOpen) {
        setMenuOpen(false);
        toggle.current?.focus();
      }
    };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [menuOpen]);
  const closeMenu = () => setMenuOpen(false);

  return (
    <header className={styles["public-header"]}>
      <div className={classNames(sectionStyles["public-container"], styles["public-header-inner"])}>
        <ProjectMark />
        {import.meta.env.MODE === "demo" && (
          <span className={styles.demo} title="Данные для демонстрации">
            Демо
          </span>
        )}
        <button
          ref={toggle}
          aria-controls="public-navigation"
          className={styles["public-menu-button"]}
          type="button"
          onClick={() => setMenuOpen((current) => !current)}
          aria-expanded={menuOpen}
          aria-label={menuOpen ? "Закрыть меню" : "Открыть меню"}
        >
          <span className={styles["public-menu-icon"]} data-open={menuOpen} aria-hidden="true">
            <Menu size={21} />
            <X size={21} />
          </span>
        </button>
        <div className={styles["public-nav-shell"]} data-open={menuOpen}>
          <nav
            id="public-navigation"
            className={menuOpen ? statusStyles["is-open"] : undefined}
            aria-label="Навигация"
          >
            <div className={styles.links} ref={links}>
              {navigation.map(({ id, label }) => (
                <a
                  key={id}
                  href={`#${id}`}
                  aria-current={activeSection === id ? "location" : undefined}
                  onClick={closeMenu}
                >
                  {label}
                </a>
              ))}
            </div>
            <a
              className={styles["public-header-cta"]}
              href={projectURL}
              target="_blank"
              rel="noreferrer"
            >
              <Github size={17} /> GitHub
            </a>
          </nav>
        </div>
      </div>
    </header>
  );
}
