import { useEffect, useRef } from "react";
import type { LucideIcon } from "lucide-react";
import styles from "./Metric.module.css";

const formatNumber = new Intl.NumberFormat("ru-RU");

interface MetricProps {
  value?: number;
  label: string;
  loading: boolean;
  icon: LucideIcon;
}

export function Metric({ value, label, loading, icon: Icon }: MetricProps) {
  const count = useRef<HTMLElement>(null);
  const number = loading ? undefined : value;
  useEffect(() => {
    const node = count.current;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (!node || number === undefined || reduced.matches || !("IntersectionObserver" in window)) return;
    let frame: number;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      observer.disconnect();
      const start = performance.now();
      const tick = (now: number) => {
        const t = reduced.matches ? 1 : Math.min(1, Math.max(0, now - start) / 850);
        node.textContent = formatNumber.format(Math.round(number * (1 - (1 - t) ** 3)));
        if (t < 1) frame = requestAnimationFrame(tick);
      };
      frame = requestAnimationFrame(tick);
    });
    observer.observe(node);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [number]);

  return (
    <div className={styles.metric}>
      <Icon aria-hidden="true" size={26} strokeWidth={1.6} />
      <div>
        <strong ref={count}>{number === undefined ? "—" : formatNumber.format(number)}</strong>
        <span>{label}</span>
      </div>
    </div>
  );
}
