import { useEffect, useRef, useState } from "react";
import { CornerDownLeft, Search, X, type LucideIcon } from "lucide-react";
import type { ViewName } from "./AppLayout";
import styles from "./QuickNav.module.css";

interface Entry {
  id: ViewName;
  label: string;
  title: string;
  subtitle: string;
  icon: LucideIcon;
}

export function QuickNav({
  items,
  onNavigate,
}: {
  items: Entry[];
  onNavigate: (view: ViewName) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const matches = items.filter((item) =>
    [item.label, item.title, item.subtitle].join(" ").toLowerCase().includes(query.trim().toLowerCase()),
  );
  const current = matches[index];

  function open() {
    setQuery("");
    setIndex(0);
    dialog.current?.showModal();
    input.current?.focus();
  }

  useEffect(() => {
    const keydown = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.code !== "KeyK" || event.defaultPrevented) return;
      if (document.querySelector('[role="dialog"],dialog[open],[aria-modal="true"]')) return;
      event.preventDefault();
      open();
    };
    document.addEventListener("keydown", keydown);
    return () => document.removeEventListener("keydown", keydown);
  }, []);

  useEffect(() => {
    if (dialog.current?.open) {
      dialog.current.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
    }
  }, [index, query]);

  function select(id: ViewName) {
    dialog.current?.close();
    onNavigate(id);
  }

  return (
    <>
      <button
        className={styles.trigger}
        onClick={open}
        aria-label="Быстрый переход"
        aria-keyshortcuts="Control+k Meta+k"
      >
        <Search size={16} />
        <span>Перейти к разделу</span>
        <kbd>{/Mac/.test(navigator.platform) ? "⌘ K" : "Ctrl K"}</kbd>
      </button>
      <dialog
        ref={dialog}
        className={styles.dialog}
        aria-label="Быстрый переход"
        onClick={(event) => {
          if (event.target === dialog.current) dialog.current?.close();
        }}
      >
        <header>
          <Search size={20} />
          <input
            ref={input}
            value={query}
            role="combobox"
            aria-label="Поиск раздела"
            aria-expanded="true"
            aria-controls="sections"
            aria-activedescendant={current && "section-" + current.id}
            placeholder="Найти раздел…"
            onChange={(event) => {
              setIndex(0);
              setQuery(event.target.value);
            }}
            onKeyDown={(event) => {
              if (!matches.length) return;
              if (event.key === "Enter" && current && !event.nativeEvent.isComposing) {
                event.preventDefault();
                select(current.id);
              }
              if (event.key === "ArrowUp" || event.key === "ArrowDown") {
                event.preventDefault();
                setIndex((index + (event.key === "ArrowUp" ? -1 : 1) + matches.length) % matches.length);
              }
            }}
          />
          <button aria-label="Закрыть" onClick={() => dialog.current?.close()}>
            <X size={18} />
          </button>
        </header>
        <div id="sections" role="listbox" aria-label="Разделы">
          {matches.map(({ id, icon: Icon, label, subtitle }, i) => (
            <button
              key={id}
              id={"section-" + id}
              tabIndex={-1}
              aria-selected={index === i}
              role="option"
              onClick={() => select(id)}
            >
              <Icon size={19} />
              <span>
                {label}
                <small>{subtitle}</small>
              </span>
              {i === index && <CornerDownLeft size={17} />}
            </button>
          ))}
        </div>
        {!matches.length && <p>Разделов по этому запросу нет</p>}
      </dialog>
    </>
  );
}
