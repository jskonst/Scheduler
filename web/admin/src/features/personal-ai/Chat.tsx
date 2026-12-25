import { useState, useRef, useEffect } from "react";
import { MessagesSquare, RotateCcw, ArrowUp, X } from "lucide-react";
import { request, login, PersonalError, type Profile } from "../personal-shared/api";
import styles from "./Chat.module.css";

type Selection = { target: string; lesson: string; date: string; label: string };
type Reply = {
  text: string;
  ticket?: string;
  choices?: string[];
  changed?: string[];
  mine?: boolean;
  files?: { Name: string; Data: string }[];
};
type Input = {
  id: string;
  text: string;
  ticket?: string;
  target?: string;
  lesson?: string;
  date?: string;
};
export function discuss(detail: Selection) {
  window.dispatchEvent(new CustomEvent("scheduler:discuss", { detail }));
}
export function useRefresh(section: string, refresh: React.Dispatch<React.SetStateAction<number>>) {
  useEffect(() => {
    function receive(e: Event) {
      if ((e as CustomEvent<string[]>).detail.includes(section)) refresh((v) => v + 1);
    }
    window.addEventListener("scheduler:changed", receive);
    return () => window.removeEventListener("scheduler:changed", receive);
  }, [section, refresh]);
}
function download(file: { Name: string; Data: string }) {
  const url = URL.createObjectURL(
    new Blob([Uint8Array.from(atob(file.Data), (x) => x.charCodeAt(0))]),
  );
  const link = document.createElement("a");
  link.download = file.Name;
  link.href = url;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
export function Chat({ profile, update }: { profile: Profile; update: (p: Profile) => void }) {
  const [open, setOpen] = useState(false);
  const [selection, select] = useState<Selection>();
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState(false);
  const [disconnected, disconnect] = useState(false);
  const [retry, setRetry] = useState<Input>();
  const [messages, setMessages] = useState<Reply[]>([
    {
      text: "Привет! Помогу разобраться с расписанием и внести личные правки.",
      choices: ["Сколько пар завтра?", "Когда следующая пара?", "Конфиденциальность"],
    },
  ]);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    function choose(e: Event) {
      select((e as CustomEvent<Selection>).detail);
      setOpen(true);
    }
    window.addEventListener("scheduler:discuss", choose);
    return () => window.removeEventListener("scheduler:discuss", choose);
  }, []);
  useEffect(() => {
    window.dispatchEvent(new Event("scheduler:dialog-state"));
    if (!open) return;
    function close() {
      setOpen(false);
    }
    function key(e: KeyboardEvent) {
      if (e.key === "Escape") close();
    }
    window.addEventListener("scheduler:close-ai", close);
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("scheduler:close-ai", close);
      window.removeEventListener("keydown", key);
    };
  }, [open]);
  useEffect(() => {
    if (open) end.current?.scrollIntoView({ block: "nearest" });
  }, [messages, open, pending]);
  async function send(text: string, ticket?: string, replay?: Input) {
    if (pending || disconnected || !text.trim()) return;
    const packet = replay ?? {
      id: crypto.randomUUID(),
      text: text.trim(),
      ticket,
      target: selection?.target,
      date: selection?.date,
      lesson: selection?.lesson,
    };
    setPending(true);
    setRetry(undefined);
    if (!replay) setMessages((list) => [...list.slice(-49), { text: packet.text, mine: true }]);
    try {
      let reply: Reply;
      try {
        reply = await request<Reply>("chat", "POST", packet);
      } catch (error) {
        if (!(error instanceof PersonalError) || error.status !== 401) throw error;
        const fresh = await login();
        if (fresh.id !== profile.id) {
          disconnect(true);
          select(undefined);
          setMessages([{text:"Аккаунт изменился. Откройте миниапп заново. Запрос не отправлен."}]);
          return;
        }
        update(fresh);
        reply = await request<Reply>("chat", "POST", packet);
      }
      setMessages((list) => (text === "Начать заново" ? [reply] : [...list, reply]));
      if (text === draft) setDraft("");
      if (text === "Начать заново" || reply.changed?.length) select(undefined);
      if (reply.changed?.length) {
        window.dispatchEvent(new CustomEvent("scheduler:changed", { detail: reply.changed }));
        if (reply.changed.includes("profile"))
          void login()
            .then((p) => {
              if (p.id === profile.id) update(p);
            })
            .catch(() => undefined);
      }
    } catch {
      setRetry(packet);
    } finally {
      setPending(false);
    }
  }
  return open ? (
    <aside className={styles.chat} data-ai-open role="dialog" aria-label="Scheduler AI">
      <header>
        <MessagesSquare size={20} />
        <strong>Scheduler AI</strong>
        <button title="Начать заново" disabled={pending} onClick={() => void send("Начать заново")}>
          <RotateCcw size={17} />
        </button>
        <button aria-label="Свернуть чат" onClick={() => setOpen(false)}>
          <X size={20} />
        </button>
      </header>
      <div role="log" className={styles.thread}>
        {messages.map((m, i) => (
          <div key={i} className={m.mine ? styles.mine : styles.answer}>
            {m.text}
            {m.files?.map((file) => (
              <button key={file.Name} onClick={() => download(file)}>
                {file.Name}
              </button>
            ))}
            {i === messages.length - 1 &&
              m.choices?.map((choice) => (
                <button key={choice} disabled={pending} onClick={() => void send(choice, m.ticket)}>
                  {choice}
                </button>
              ))}
          </div>
        ))}
        {pending && <small>Проверяю…</small>}
        {retry && (
          <button onClick={() => void send(retry.text, retry.ticket, retry)}>
            Нет ответа. Проверить ещё раз
          </button>
        )}
        <div ref={end} />
      </div>
      {selection && (
        <button className={styles.context} onClick={() => select(undefined)}>
          {selection.label}
          <X size={16} />
        </button>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void send(draft);
        }}
      >
        <input
          value={draft}
          maxLength={1024}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Спросите о расписании"
          aria-label="Сообщение"
          disabled={pending || disconnected}
        />
        <button aria-label="Отправить" disabled={!draft.trim() || pending || disconnected}>
          <ArrowUp size={21} />
        </button>
      </form>
    </aside>
  ) : (
    <button className={styles.launch} onClick={() => setOpen(true)}>
      <MessagesSquare size={18} />
      Scheduler AI
    </button>
  );
}
