import { Link } from "react-router-dom";
import { Img } from "../components/ui";
import { plural, timeAgo } from "../format";
import { IconPlay } from "../premier/icons";
import { AgentIcon, AgentPortrait } from "../premier/ui";
import { playedOn, thumbnail } from "./time";
import type { VodPerson, VodSummary } from "./types";

/** A VOD's YouTube thumbnail, or the agent's portrait when YouTube has none (a private or deleted video). */
export function Thumb({ vod, className = "" }: { vod: Pick<VodSummary, "video_id" | "agent">; className?: string }) {
  return (
    <span className={`vod-thumb ${className}`}>
      <Img src={thumbnail(vod.video_id)} alt="" fallback={<AgentPortrait agent={vod.agent} className="vod-thumb-blank" />} />
      <span className="vod-thumb-play" aria-hidden="true">
        <IconPlay size={16} />
      </span>
      {vod.agent && <AgentIcon agent={vod.agent} size={28} className="vod-thumb-agent" />}
    </span>
  );
}

export function PersonLink({ person }: { person: VodPerson }) {
  return person.member ? <Link to={`/players/${person.member}`}>{person.display_name}</Link> : <span>{person.display_name}</span>;
}

/** A VOD in a grid: thumbnail, title, whose it is, and how much has been said about it. */
export function VodCard({ vod }: { vod: VodSummary }) {
  return (
    <article className="vod-card">
      <Link to={`/vods/${vod.id}`} className="vod-card-link" aria-label={`${vod.title}: open the VOD`}>
        <Thumb vod={vod} />
      </Link>
      <div className="vod-card-body">
        <h3 className="vod-card-title">
          <Link to={`/vods/${vod.id}`}>{vod.title}</Link>
        </h3>
        <p className="vod-card-meta">
          <PersonLink person={vod.player} /> · {vod.agent?.name ?? "Unknown agent"}
          {vod.map ? ` · ${vod.map.name}` : ""}
        </p>
        <p className="dim small">
          Played {playedOn(vod.played_on)} · {vod.comments ? plural(vod.comments, "note") : "no notes yet"}
          {vod.last_comment_at ? ` · last ${timeAgo(vod.last_comment_at)}` : ""}
        </p>
      </div>
    </article>
  );
}
