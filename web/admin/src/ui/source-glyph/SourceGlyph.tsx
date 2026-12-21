import { Atom, Landmark, Zap, Cog } from "lucide-react";
import { classNames } from "../../../../shared/classNames";
import styles from "./SourceGlyph.module.css";
import stateStyles from "../state/State.module.css";

export function SourceGlyph({ name, small = false }: { name: string; small?: boolean }) {
  const title = name.toUpperCase();
  const Icon = title === "ИГЭУ" ? Zap : title === "ИГХТУ" ? Atom : title === "ИВГПУ" ? Cog : Landmark;
  return (
    <div
      className={classNames(styles["source-glyph"], small ? stateStyles["is-small"] : undefined)}
      aria-hidden="true"
      data-university={title}
    >
      <Icon size={small ? 17 : 22} strokeWidth={1.7} />
    </div>
  );
}
