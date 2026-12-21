import { useLayoutEffect, useRef, useState } from "react";
import { CalendarX2, Check, Clock3, MapPin, RotateCcw, UserRound, X } from "lucide-react";
import styles from "./PreviewEditor.module.css";

export interface Sample {
  subject: string;
  day: string;
  time: string;
  room: string;
  name: string;
  teaching: boolean;
}

export type Edit = Pick<Sample, "room" | "name"> & { cancelled: boolean };

type Props = {
  source: HTMLButtonElement;
  sample: Sample;
  edit?: Edit;
  onClose: () => void;
  onApply: (value: Edit | undefined) => void;
};

const reduced = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function origin(dialog: HTMLDialogElement, source: HTMLElement) {
  const box = dialog.getBoundingClientRect();
  const rect = (source.closest("article") || source).getBoundingClientRect();
  const x = rect.left - box.left + (rect.width - box.width) / 2;
  const y = rect.top - box.top + (rect.height - box.height) / 2;
  const scale = Math.min(1, Math.max(0.1, rect.width / box.width));
  return {
    transform: `translate(${x}px,${y}px) scale(${scale})`,
    clipPath: `inset(${Math.max(0, (box.height - rect.height / scale) / 2)}px 0 round 22px)`,
    opacity: 0.1,
  };
}

export function PreviewEditor({ sample, source, edit, onClose, onApply }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closing = useRef(false);
  const [room, setRoom] = useState(edit?.room ?? sample.room);
  const [name, setName] = useState(edit?.name ?? sample.name);
  const [cancelled, setCancelled] = useState(edit?.cancelled ?? false);
  const changed = cancelled || room.trim() !== sample.room || name.trim() !== sample.name;

  useLayoutEffect(() => {
    const element = dialog.current!;
    element.showModal();
    const animation =
      !reduced() &&
      element.animate(
        [origin(element, source), { transform: "none", clipPath: "inset(0 round 24px)", opacity: 1 }],
        { duration: 490, easing: "cubic-bezier(.16,.91,.26,1)" },
      );
    return () => {
      if (animation) animation.cancel();
      element.close();
      source.focus({ preventScroll: true });
    };
  }, [source]);

  function finish(action: () => void) {
    if (closing.current) return;
    closing.current = true;
    const element = dialog.current!;
    if (reduced()) return action();
    element.dataset.leaving = "true";
    const animation = element.animate(
      [{ clipPath: "inset(0 round 24px)", opacity: 1, transform: "none" }, origin(element, source)],
      { duration: 265, easing: "cubic-bezier(.5,0,.7,.5)", fill: "forwards" },
    );
    animation.onfinish = action;
  }

  return (
    <dialog
      ref={dialog}
      className={styles.editor}
      aria-labelledby="sample-subject"
      onCancel={(event) => {
        event.preventDefault();
        finish(onClose);
      }}
      onClick={(event) => {
        if (event.target === dialog.current) finish(onClose);
      }}
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          finish(() =>
            onApply(
              changed
                ? { room: room.trim() || sample.room, name: name.trim() || sample.name, cancelled }
                : undefined,
            ),
          );
        }}
      >
        <header>
          <span>Пример личной правки</span>
          <button type="button" aria-label="Закрыть" onClick={() => finish(onClose)}>
            <X size={20} />
          </button>
        </header>
        <h2 id="sample-subject">{sample.subject}</h2>
        <p>
          <Clock3 size={15} /> {sample.day} · {sample.time}
        </p>
        <fieldset disabled={cancelled}>
          <label>
            <MapPin size={16} /> Аудитория
            <input
              maxLength={14}
              required
              value={room}
              onChange={(event) => setRoom(event.target.value)}
            />
          </label>
          {!sample.teaching && (
            <label>
              <UserRound size={16} /> Преподаватель
              <input
                maxLength={40}
                required
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </label>
          )}
        </fieldset>
        <button
          className={styles.cancel}
          type="button"
          role="switch"
          aria-checked={cancelled}
          onClick={() => setCancelled(!cancelled)}
        >
          <CalendarX2 size={17} /> Отменить пару для себя <i />
        </button>
        <p>Изменения видны только в этом примере до перезагрузки страницы.</p>
        <footer>
          <button
            type="button"
            onClick={() => finish(() => onApply(undefined))}
            disabled={!edit && !changed}
          >
            <RotateCcw size={16} /> Сбросить
          </button>
          <button type="submit" disabled={!cancelled && (!room.trim() || !name.trim())}>
            <Check size={18} /> Применить
          </button>
        </footer>
      </form>
    </dialog>
  );
}
