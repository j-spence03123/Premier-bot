import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { kda, num, signed } from "../format";
import type { Agent, MapArt, PlayerRef, Result, Tier } from "../types";

/** An image that quietly falls back to `fallback` when it can't load (offline, or art not in the catalogue). */
export function Img({ src, alt, className, fallback }: { src: string | null | undefined; alt: string; className?: string; fallback?: ReactNode }) {
  const [failed, setFailed] = useState(false);
  if (!src || failed) return <>{fallback ?? null}</>;
  return <img src={src} alt={alt} className={className} loading="lazy" decoding="async" onError={() => setFailed(true)} />;
}

const RESULT_TEXT: Record<"win" | "loss" | "none", { letter: string; label: string }> = {
  win: { letter: "W", label: "Win" },
  loss: { letter: "L", label: "Loss" },
  none: { letter: "–", label: "Result unknown" },
};

/** A win or loss, readable without colour: a letter and an arrow, with the full word for screen readers. */
export function ResultTag({ result, long = false }: { result: Result; long?: boolean }) {
  const kind = result ?? "none";
  const text = RESULT_TEXT[kind];
  return (
    <span className={`result result-${kind}`} title={text.label}>
      <span aria-hidden="true" className="result-icon">
        {kind === "win" ? "▲" : kind === "loss" ? "▼" : "•"}
      </span>
      <span className="result-letter" aria-hidden={long ? undefined : "true"}>
        {long ? text.label : text.letter}
      </span>
      {!long && <span className="sr-only">{text.label}</span>}
    </span>
  );
}

export function RankBadge({ tier, rr, size = "md", unavailable = "Rank unavailable" }: { tier: Tier | null | undefined; rr?: number | null; size?: "sm" | "md" | "lg"; unavailable?: string }) {
  if (!tier) return <span className={`rank rank-${size} rank-missing`}>{unavailable}</span>;
  return (
    <span className={`rank rank-${size}`}>
      <Img src={tier.icon} alt="" className="rank-icon" fallback={<span className="rank-icon rank-icon-blank" aria-hidden="true" />} />
      <span className="rank-text">
        <span className="rank-name">{tier.name ?? "Unknown rank"}</span>
        {rr !== undefined && rr !== null && tier.id >= 3 && <span className="rank-rr">{rr} RR</span>}
      </span>
    </span>
  );
}

export function AgentIcon({ agent, size = 32 }: { agent: Agent | null | undefined; size?: number }) {
  const name = agent?.name ?? "Unknown agent";
  const blank = (
    <span className="agent-icon agent-blank" style={{ width: size, height: size }} aria-label={name} role="img">
      {name.slice(0, 2)}
    </span>
  );
  return (
    <span className="agent-wrap" title={name}>
      <Img src={agent?.icon} alt={name} className="agent-icon" fallback={blank} />
    </span>
  );
}

export function MapThumb({ map, className = "map-thumb" }: { map: MapArt; className?: string }) {
  return (
    <span className={className}>
      <Img src={map.list ?? map.splash} alt="" fallback={<span className="map-blank" aria-hidden="true" />} />
      <span className="map-name">{map.name}</span>
    </span>
  );
}

export function playerPath(ref: Pick<PlayerRef, "member" | "account">): string {
  return `/players/${ref.member}/${ref.account}`;
}

export function PlayerLink({ player, showRiotId = false }: { player: PlayerRef; showRiotId?: boolean }) {
  return (
    <Link to={playerPath(player)} className="player-link">
      <span className="player-name">{player.display_name}</span>
      {(showRiotId || player.slot === "smurf") && (
        <span className="player-riot">
          {player.riot_id}
          {player.slot === "smurf" && <span className="chip chip-quiet">smurf</span>}
        </span>
      )}
    </Link>
  );
}

export function RRChange({ value }: { value: number | null | undefined }) {
  if (value === null || value === undefined) return <span className="muted" title="RR change unavailable">–</span>;
  const kind = value > 0 ? "up" : value < 0 ? "down" : "flat";
  return (
    <span className={`rr rr-${kind}`}>
      <span aria-hidden="true">{kind === "up" ? "▲" : kind === "down" ? "▼" : ""}</span>
      {signed(value)}
    </span>
  );
}

export function KDA({ k, d, a }: { k: number | null; d: number | null; a: number | null }) {
  return (
    <span className="kda" aria-label={`${num(k)} kills, ${num(d)} deaths, ${num(a)} assists`}>
      {kda(k, d, a)}
    </span>
  );
}

export function Panel({ title, note, children, className = "", actions }: { title?: ReactNode; note?: ReactNode; children: ReactNode; className?: string; actions?: ReactNode }) {
  return (
    <section className={`panel ${className}`}>
      {(title || note || actions) && (
        <header className="panel-head">
          <div>
            {title && <h2>{title}</h2>}
            {note && <p className="panel-note">{note}</p>}
          </div>
          {actions}
        </header>
      )}
      {children}
    </section>
  );
}

export function StatTile({ label, value, detail }: { label: string; value: ReactNode; detail?: ReactNode }) {
  return (
    <div className="stat">
      <span className="stat-label">{label}</span>
      <span className="stat-value">{value}</span>
      {detail && <span className="stat-detail">{detail}</span>}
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

export function SampleNote({ children }: { children: ReactNode }) {
  return <span className="sample">{children}</span>;
}
