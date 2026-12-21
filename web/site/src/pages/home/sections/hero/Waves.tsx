import styles from "./Waves.module.css";

const strands = Array.from({ length: 60 }, (_, i) => {
  const t = i / 59;
  return (
    <path
      key={i}
      opacity={0.18 + 0.6 * Math.pow(t, 3)}
      d={`M-50 ${660 + 150 * t} C420 ${990 - 385 * t} 590 ${30 + 650 * t} 945 ${325 + 85 * t} S1440 ${630 - 900 * t} 1710 ${-100 + 390 * t}`}
    />
  );
});

export function Waves() {
  return (
    <div className={styles.background} aria-hidden="true">
      <svg viewBox="0 0 1600 740" preserveAspectRatio="none" fill="none">
        <defs>
          <linearGradient id="spectrum">
            <stop stopColor="#9565fc" stopOpacity="0" />
            <stop offset=".27" stopColor="#9253ec" stopOpacity=".23" />
            <stop offset=".52" stopColor="#b188ff" />
            <stop offset=".76" stopColor="#8241ec" />
            <stop offset=".92" stopColor="#d0afff" />
            <stop offset="1" stopColor="#a163ff" />
          </linearGradient>
        </defs>
        <g stroke="url(#spectrum)" strokeWidth=".85">
          {strands}
        </g>
      </svg>
    </div>
  );
}
