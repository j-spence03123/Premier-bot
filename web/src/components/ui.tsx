import { useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { kd, kdTone, num, signed } from "../format";
import { tagStyle } from "../tags";
import type { Agent, PlayerRef, Result, Tier } from "../types";

/** An image that quietly falls back to `fallback` when it can't load (offline, or art not in the catalogue). */
export function Img({ src, alt, className, fallback, style }: { src: string | null | undefined; alt: string; className?: string; fallback?: ReactNode; style?: CSSProperties }) {
  const [failed, setFailed] = useState(false);
  if (!src || failed) return <>{fallback ?? null}</>;
  return <img src={src} alt={alt} className={className} style={style} loading="lazy" decoding="async" onError={() => setFailed(true)} />;
}

export function resultKind(result: Result): "w" | "l" | "n" {
  return result === "win" ? "w" : result === "loss" ? "l" : "n";
}

const RESULT_WORD = { w: "Win", l: "Loss", n: "No result" } as const;

/** W/L chips, as on the bot's player history card. Colour is always paired with the letter. */
export function Chips({ results, label }: { results: Result[]; label: string }) {
  return (
    <span className="chips" role="img" aria-label={label}>
      {results.map((result, index) => {
        const kind = resultKind(result);
        return (
          <span key={index} className={`chip-wl ${kind}`} style={{ "--order": index } as CSSProperties} title={RESULT_WORD[kind]} aria-hidden="true">
            {kind === "w" ? "W" : kind === "l" ? "L" : "–"}
          </span>
        );
      })}
    </span>
  );
}

/** The result pill: an arrow and the score, tinted green or red. */
export function Pill({ result, us, them }: { result: Result; us: number | null | undefined; them: number | null | undefined }) {
  const kind = resultKind(result);
  const score = typeof us === "number" && typeof them === "number" ? `${us}-${them}` : kind === "n" ? "–" : RESULT_WORD[kind];
  return (
    <span className={`pill ${kind}`}>
      <span aria-hidden="true">{kind === "w" ? "▲" : kind === "l" ? "▼" : "•"}</span> {score}
      <span className="sr-only">{RESULT_WORD[kind]}</span>
    </span>
  );
}

/** A play tag (MVP, ENTRY, CLUTCH x2...) in the bot's colours. */
export function Tag({ tag }: { tag: string }) {
  const style = tagStyle(tag);
  return (
    <span className={`tag ${style.solid ? "solid" : ""}`} style={{ "--tag-fill": style.fill, "--tag-ink": style.ink } as CSSProperties}>
      {tag}
    </span>
  );
}

export function Tags({ tags }: { tags: string[] }) {
  if (!tags.length) return null;
  return (
    <span className="tags">
      {tags.map((tag) => (
        <Tag key={tag} tag={tag} />
      ))}
    </span>
  );
}

export function AgentIcon({ agent, className = "portrait" }: { agent: Agent | null | undefined; className?: string }) {
  const name = agent?.name ?? "Unknown agent";
  return (
    <Img
      src={agent?.icon}
      alt={name}
      className={className}
      fallback={
        <span className={`${className} portrait-blank`} role="img" aria-label={name}>
          {name.slice(0, 2)}
        </span>
      }
    />
  );
}

export function RankIcon({ tier, className = "rank-icon" }: { tier: Tier | null | undefined; className?: string }) {
  return <Img src={tier?.icon} alt={tier?.name ?? "Unranked"} className={className} fallback={<span className={`${className} rank-icon-blank`} aria-hidden="true" />} />;
}

export function playerPath(ref: Pick<PlayerRef, "member" | "account">): string {
  return `/players/${ref.member}/${ref.account}`;
}

export function RRChange({ value, suffix }: { value: number | null | undefined; suffix?: string }) {
  if (value === null || value === undefined) return <span className="dim" title="RR change unavailable">–</span>;
  const tone = value > 0 ? "green" : value < 0 ? "red" : "";
  return (
    <span className={tone}>
      {signed(value)}
      {suffix && <small>{suffix}</small>}
    </span>
  );
}

export function KD({ k, d }: { k: number | null | undefined; d: number | null | undefined }) {
  const tone = kdTone(k, d);
  return <span className={tone === "good" ? "green" : tone === "bad" ? "red" : ""}>{kd(k ?? null, d ?? null)}</span>;
}

export function KDA({ k, d, a }: { k: number | null; d: number | null; a: number | null }) {
  return (
    <span className="kda" aria-label={`${num(k)} kills, ${num(d)} deaths, ${num(a)} assists`}>
      {num(k)}
      <span className="sep">/</span>
      {num(d)}
      <span className="sep">/</span>
      {num(a)}
    </span>
  );
}

/** A thin horizontal bar, filled to `value` out of `max`. */
export function Bar({ value, max, tone = "blue", label }: { value: number | null | undefined; max: number; tone?: "blue" | "gold"; label?: string }) {
  const share = typeof value === "number" && max > 0 ? Math.min(100, Math.max(0, (100 * value) / max)) : 0;
  return (
    <span className="bar" role={label ? "meter" : undefined} aria-label={label} aria-valuemin={label ? 0 : undefined} aria-valuemax={label ? max : undefined} aria-valuenow={label && typeof value === "number" ? value : undefined}>
      <span className={tone} style={{ width: `${share}%` }} />
    </span>
  );
}

export function Stat({ label, children, className = "" }: { label: string; children: ReactNode; className?: string }) {
  return (
    <div className={`stat ${className}`}>
      <div className="label">{label}</div>
      <b className="num">{children}</b>
    </div>
  );
}

export function Card({ children, className = "", label, actions }: { children: ReactNode; className?: string; label?: ReactNode; actions?: ReactNode }) {
  return (
    <section className={`card ${className}`}>
      {(label || actions) && (
        <div className="card-head">
          {label && <h2 className="label">{label}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export function SectionTitle({ title, note, tone }: { title: string; note?: ReactNode; tone?: "green" | "red" }) {
  return (
    <div className="section-title">
      <h2 className={tone ?? ""}>{title}</h2>
      {note && <span className="label">{note}</span>}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <p className="empty-title">{title}</p>
      {children && <p className="empty-body">{children}</p>}
    </div>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="loading" role="status">
      <span className="spinner" aria-hidden="true" />
      {label}…
    </div>
  );
}

/** A segmented control: a row of choices with one picked, and a highlight that slides across to the new pick.
 *  Arrow keys move between choices, as in a native segmented control. */
export function Segmented<T extends string>({ options, value, onChange, label }: {
  options: { value: T; label: ReactNode }[];
  value: T;
  onChange: (value: T) => void;
  label: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [thumb, setThumb] = useState<{ x: number; width: number; moved: boolean } | null>(null);

  useLayoutEffect(() => {
    const root = box.current;
    if (!root) return;
    const place = () => {
      const on = root.querySelector<HTMLButtonElement>("button[aria-checked='true']");
      if (!on) return;
      setThumb((last) => ({ x: on.offsetLeft, width: on.offsetWidth, moved: last !== null }));
    };
    place();
    const observer = new ResizeObserver(place);
    observer.observe(root);
    return () => observer.disconnect();
  }, [value, options.length]);

  const step = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const move = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 0;
    if (!move) return;
    event.preventDefault();
    const next = options[(index + move + options.length) % options.length];
    if (!next) return;
    onChange(next.value);
    box.current?.querySelectorAll<HTMLButtonElement>("button")[options.indexOf(next)]?.focus();
  };

  return (
    <div ref={box} className={`seg${thumb ? " sliding" : ""}`} role="radiogroup" aria-label={label}>
      {thumb && (
        <span
          className={`seg-thumb${thumb.moved ? " moved" : ""}`}
          aria-hidden="true"
          style={{ width: thumb.width, transform: `translateX(${thumb.x}px)` }}
        />
      )}
      {options.map((option, index) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={option.value === value}
          tabIndex={option.value === value ? 0 : -1}
          className={option.value === value ? "on" : ""}
          onClick={() => onChange(option.value)}
          onKeyDown={(event) => step(event, index)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
