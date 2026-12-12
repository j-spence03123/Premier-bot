import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { ApiError, ApiState } from "../api";
import { Img } from "../components/ui";
import { shortDate } from "../format";
import {
  IconCheck,
  IconChevron,
  IconInfo,
  IconMinus,
  IconQuestion,
  IconRefresh,
  IconShield,
  IconSpark,
  IconSword,
  IconX,
} from "./icons";
import { postJson, usePremier } from "./state";
import type { AgentArt, Availability, Insight, MapArt, MatchResult, MatchRow, Sides, TeamBadgeInfo, Window } from "./types";

// ---------- Small formatting ----------
export function pct(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : `${value}%`;
}

export function fixed(value: number | null | undefined, digits = 2): string {
  return value === null || value === undefined ? "–" : value.toFixed(digits);
}

export function inZone(iso: string, zone: string | undefined, options: Intl.DateTimeFormatOptions): string {
  try {
    return new Date(iso).toLocaleString(undefined, { ...options, timeZone: zone });
  } catch {
    return new Date(iso).toLocaleString(undefined, options);
  }
}

export function record(wins: number, losses: number, draws = 0): string {
  return draws ? `${wins}W ${losses}L ${draws}D` : `${wins}W ${losses}L`;
}

const RESULT_LETTER: { [key in MatchResult]: string } = { win: "W", loss: "L", draw: "D" };
const RESULT_WORD: { [key in MatchResult]: string } = { win: "Win", loss: "Loss", draw: "Draw" };

// ---------- Teams, maps and agents ----------
/** A team's emblem: HenrikDev's image when there is one, else its tag on the team's own colours. */
export function TeamBadge({ team, size = 40, className = "" }: { team: TeamBadgeInfo | null | undefined; size?: number; className?: string }) {
  const colours = team?.icon?.colours ?? [];
  const text = (team?.tag || team?.name || "?").slice(0, 4);
  const style = {
    width: size,
    height: size,
    "--team-a": colours[0] ?? "#2a282e",
    "--team-b": colours[1] ?? "#1c1b20",
    "--team-ink": colours[2] ?? "#f7f6f8",
    fontSize: Math.max(7, Math.round(size / (text.length > 3 ? 4.4 : 3.4))),
  } as CSSProperties;
  const label = team ? `${team.name}${team.tag ? ` (${team.tag})` : ""}` : "Unknown team";
  const monogram = (
    <span className={`team-badge ${className}`} style={style} role="img" aria-label={label}>
      <span aria-hidden="true">{text}</span>
    </span>
  );
  if (!team?.icon?.url) return monogram;
  return <Img src={team.icon.url} alt={label} className={`team-badge team-badge-img ${className}`} style={{ width: size, height: size }} fallback={monogram} />;
}

/** Wide map art with the page's dark gradient over it. Falls back to a plain panel when the art can't load. */
export function MapBanner({ art, children, className = "", tall = false }: { art: MapArt | null | undefined; children?: ReactNode; className?: string; tall?: boolean }) {
  const [failed, setFailed] = useState(false);
  const src = art?.splash || art?.premier || art?.list || null;
  return (
    <div className={`map-banner ${tall ? "tall" : ""} ${className}`}>
      {src && !failed && <img src={src} alt="" aria-hidden="true" className="map-banner-art" onError={() => setFailed(true)} />}
      <div className="map-banner-shade" aria-hidden="true" />
      <div className="map-banner-body">{children}</div>
    </div>
  );
}

export function MapThumb({ art, className = "map-thumb" }: { art: MapArt | null | undefined; className?: string }) {
  const name = art?.name ?? "Map";
  return (
    <Img
      src={art?.list || art?.splash}
      alt={name}
      className={className}
      fallback={<span className={`${className} map-thumb-blank`} role="img" aria-label={name}>{name.slice(0, 2)}</span>}
    />
  );
}

export function AgentIcon({ agent, size = 32, className = "" }: { agent: AgentArt | null | undefined; size?: number; className?: string }) {
  const name = agent?.name ?? "No agent";
  const style = { width: size, height: size } as CSSProperties;
  return (
    <span className={`agent-icon ${className}`} style={style}>
      <Img src={agent?.icon} alt={name} fallback={<span className="agent-icon-blank" role="img" aria-label={name}>{name.slice(0, 2)}</span>} />
    </span>
  );
}

/** An agent's full portrait over their own background colours, as on the agent select screen. */
export function AgentPortrait({ agent, className = "" }: { agent: AgentArt | null | undefined; className?: string }) {
  const colours = agent?.colours ?? [];
  const style = {
    "--agent-a": colours[0] ?? "#2a282e",
    "--agent-b": colours[2] ?? colours[1] ?? "#1c1b20",
  } as CSSProperties;
  return (
    <div className={`agent-portrait ${className}`} style={style} aria-hidden="true">
      <Img src={agent?.portrait} alt="" fallback={<span className="agent-portrait-blank">{agent?.name?.slice(0, 2) ?? ""}</span>} />
    </div>
  );
}

export function RoleIcon({ agent, size = 16 }: { agent: AgentArt | null | undefined; size?: number }) {
  if (!agent?.role) return null;
  return (
    <span className="role-icon" title={agent.role} style={{ width: size, height: size }}>
      <Img src={agent.role_icon} alt={agent.role} fallback={<span className="role-icon-blank">{agent.role.slice(0, 1)}</span>} />
    </span>
  );
}

// ---------- Results ----------
export function ResultPill({ result, score }: { result: MatchResult; score?: { us: number; them: number } }) {
  return (
    <span className={`pill ${result === "win" ? "w" : result === "loss" ? "l" : "n"}`}>
      <span aria-hidden="true">{RESULT_LETTER[result]}</span>
      {score && <span className="num"> {score.us}–{score.them}</span>}
      <span className="sr-only"> {RESULT_WORD[result]}</span>
    </span>
  );
}

export function Form({ results, label }: { results: MatchResult[]; label: string }) {
  if (!results.length) return <span className="dim">No matches yet</span>;
  return (
    <span className="chips" role="img" aria-label={`${label}: ${results.map((item) => RESULT_WORD[item]).join(", ")}`}>
      {results.map((result, index) => (
        <span key={index} className={`chip-wl ${result === "win" ? "w" : result === "loss" ? "l" : "n"}`} aria-hidden="true">
          {RESULT_LETTER[result]}
        </span>
      ))}
    </span>
  );
}

/** A list of Premier matches, newest first, each linking to its match centre. */
export function MatchList({ rows, empty = "No matches yet.", showStage = false }: { rows: MatchRow[]; empty?: string; showStage?: boolean }) {
  if (!rows.length) return <p className="dim small">{empty}</p>;
  return (
    <ul className="pm-list">
      {rows.map((row) => (
        <li key={row.id}>
          <Link to={`/premier/match/${row.id}`} className="pm-row">
            <MapThumb art={row.map} />
            <span className="pm-what">
              <span className="pm-opp">
                <TeamBadge team={row.opponent} size={22} />
                <span className="pm-opp-name">{row.opponent.name}</span>
              </span>
              <span className="dim small">
                {row.map.name} · {shortDate(row.started_at)}
                {row.kind === "tournament" ? " · Playoffs" : ""}
                {showStage && row.stage ? ` · ${row.stage}` : ""}
              </span>
            </span>
            {typeof row.points === "number" && row.kind !== "tournament" && (
              <span className="pm-points num dim" title="Premier points from this match">+{row.points}</span>
            )}
            <ResultPill result={row.result} score={row.score} />
            <IconChevron className="pm-chev" />
          </Link>
        </li>
      ))}
    </ul>
  );
}

// ---------- Rates ----------
export function RateBar({ value, label, tone = "green" }: { value: number | null | undefined; label: string; tone?: "green" | "blue" | "gold" | "red" }) {
  const share = typeof value === "number" ? Math.max(0, Math.min(100, value)) : 0;
  return (
    <span className="rate-bar" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={typeof value === "number" ? value : undefined}>
      <span className={`rate-fill ${tone}`} style={{ width: `${share}%` }} />
    </span>
  );
}

export function SideSplit({ sides, compact = false }: { sides: Sides; compact?: boolean }) {
  const rows: [keyof Sides, string, ReactNode][] = [
    ["attack", "Attack", <IconSword key="a" size={15} />],
    ["defence", "Defence", <IconShield key="d" size={15} />],
  ];
  return (
    <div className={`side-split ${compact ? "compact" : ""}`}>
      {rows.map(([key, label, icon]) => {
        const side = sides[key];
        return (
          <div key={key} className={`side-row ${key}`}>
            <span className="side-name">{icon}{label}</span>
            <RateBar value={side.rate} label={`${label} round win rate`} tone={key === "attack" ? "gold" : "blue"} />
            <span className="num side-rate">{pct(side.rate)}</span>
            {!compact && <span className="num dim small side-count">{side.won}/{side.played}</span>}
          </div>
        );
      })}
    </div>
  );
}

// ---------- Insights ----------
export function InsightCard({ insight, title = "Insight", className = "" }: { insight: Insight | null | undefined; title?: string; className?: string }) {
  if (!insight?.text) return null;
  const ai = insight.source !== "stats";
  return (
    <section className={`card insight ${className}`} aria-label={title}>
      <div className="card-head">
        <h2 className="label insight-title"><IconSpark size={14} /> {title}</h2>
        <span className="insight-source dim small" title={ai ? "Worded by AI from the team's own statistics; every number is checked against them." : "Worked out from the team's statistics."}>
          {ai ? "AI summary of your stats" : "From your stats"}
        </span>
      </div>
      <p className="insight-text">{insight.text}</p>
    </section>
  );
}

// ---------- Time ----------
function remaining(ms: number): string {
  if (ms <= 0) return "now";
  const minutes = Math.floor(ms / 60_000);
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  const mins = minutes % 60;
  if (days) return `${days}d ${hours}h`;
  if (hours) return `${hours}h ${mins.toString().padStart(2, "0")}m`;
  return `${mins}m`;
}

/** Time until `to`, updating every half minute; "open" while the window runs. */
export function Countdown({ window: slot, className = "" }: { window: Pick<Window, "start" | "end">; className?: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);
  const start = Date.parse(slot.start);
  const end = Date.parse(slot.end);
  if (now >= end) return <span className={`countdown closed ${className}`}>Queue closed</span>;
  if (now >= start) return <span className={`countdown open ${className}`} role="status">Queue open · closes in {remaining(end - now)}</span>;
  return (
    <span className={`countdown ${className}`}>
      <span className="label">Queue opens in</span> <b className="num">{remaining(start - now)}</b>
    </span>
  );
}

// ---------- Availability ----------
export const AVAILABILITY_LABEL: { [key in Availability]: string } = { available: "Available", maybe: "Maybe", unavailable: "Unavailable" };

export function AvailabilityBadge({ status }: { status: Availability | null | undefined }) {
  const icon = status === "available" ? <IconCheck size={13} /> : status === "unavailable" ? <IconX size={13} /> : status === "maybe" ? <IconQuestion size={13} /> : <IconMinus size={13} />;
  return (
    <span className={`avail ${status ?? "none"}`}>
      {icon}
      {status ? AVAILABILITY_LABEL[status] : "No reply"}
    </span>
  );
}

/** The viewer's own answer for a queue window, saved straight away. */
export function AvailabilityPicker({ window: slot, onSaved }: { window: Window; onSaved?: () => void }) {
  const { ctx } = usePremier();
  const [mine, setMine] = useState<Availability | null>(slot.mine);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setMine(slot.mine), [slot.mine, slot.start]);
  const closed = slot.state === "closed";

  const choose = async (status: Availability | null) => {
    const previous = mine;
    setMine(status);
    setSaving(true);
    setError(null);
    try {
      await postJson("/api/premier/availability", { window: slot.start, status }, ctx.csrf);
      onSaved?.();
    } catch (failure) {
      setMine(previous);
      setError(failure instanceof Error ? failure.message : "Couldn't save.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="avail-picker">
      <div className="avail-buttons" role="group" aria-label="Your availability for this queue window">
        {(["available", "maybe", "unavailable"] as Availability[]).map((status) => (
          <button
            key={status}
            type="button"
            className={`avail-btn ${status} ${mine === status ? "on" : ""}`}
            aria-pressed={mine === status}
            disabled={saving || closed}
            onClick={() => choose(mine === status ? null : status)}
          >
            {status === "available" ? <IconCheck size={14} /> : status === "maybe" ? <IconQuestion size={14} /> : <IconX size={14} />}
            {AVAILABILITY_LABEL[status]}
          </button>
        ))}
      </div>
      {closed && <span className="dim small">This window has closed.</span>}
      {error && <span className="form-error" role="alert">{error}</span>}
    </div>
  );
}

export function AvailabilityCounts({ window: slot }: { window: Window }) {
  const { counts } = slot;
  return (
    <span className="avail-counts small">
      <span className="green"><IconCheck size={13} /> {counts.available}</span>
      <span className="gold"><IconQuestion size={13} /> {counts.maybe}</span>
      <span className="red"><IconX size={13} /> {counts.unavailable}</span>
      <span className="dim"><IconMinus size={13} /> {counts.none}</span>
      <span className="sr-only">
        {counts.available} available, {counts.maybe} maybe, {counts.unavailable} unavailable, {counts.none} not replied
      </span>
    </span>
  );
}

// ---------- Page states ----------
export function Skeleton({ lines = 3, hero = true }: { lines?: number; hero?: boolean }) {
  return (
    <div className="page" aria-busy="true" role="status">
      <span className="sr-only">Loading…</span>
      {hero && <div className="skel skel-hero" />}
      <div className="skel-row">
        {Array.from({ length: 3 }, (_, index) => <div key={index} className="skel skel-tile" />)}
      </div>
      {Array.from({ length: lines }, (_, index) => <div key={index} className="skel skel-line" />)}
    </div>
  );
}

export function Problem({ error, retry }: { error: ApiError; retry?: () => void }) {
  return (
    <div className="page">
      <div className="empty" role="alert">
        <p className="empty-title">{error.status === 404 ? "Not found" : error.status === 503 ? "No data yet" : "Couldn't load this page"}</p>
        <p className="empty-body">{error.message}</p>
        {retry && error.status !== 404 && (
          <button type="button" className="btn" onClick={retry}><IconRefresh size={15} /> Try again</button>
        )}
      </div>
    </div>
  );
}

/** Loading, error or the page, for one API state. */
export function Loaded<T>({ state, children, lines }: { state: ApiState<T>; children: (data: T) => ReactNode; lines?: number }) {
  if (state.error && !state.data) return <Problem error={state.error} retry={state.reload} />;
  if (!state.data) return <Skeleton lines={lines} />;
  return <>{children(state.data)}</>;
}

export function Note({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "warn" }) {
  return (
    <p className={`pnote ${tone}`}>
      <IconInfo size={15} />
      <span>{children}</span>
    </p>
  );
}

export function StatTile({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "green" | "red" | "gold" | "blue" }) {
  return (
    <div className="ptile">
      <span className="label">{label}</span>
      <b className={`num ptile-value ${tone ?? ""}`}>{value}</b>
      {sub && <span className="dim small">{sub}</span>}
    </div>
  );
}

export function PageHead({ kicker, title, children }: { kicker?: ReactNode; title: ReactNode; children?: ReactNode }) {
  return (
    <div className="phead">
      <div>
        {kicker && <span className="label">{kicker}</span>}
        <h1>{title}</h1>
      </div>
      {children && <div className="phead-actions">{children}</div>}
    </div>
  );
}
