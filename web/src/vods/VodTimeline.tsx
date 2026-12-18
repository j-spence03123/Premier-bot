import { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useApi } from "../api";
import { plural, timeAgo } from "../format";
import { IconPlus } from "../premier/icons";
import { AgentIcon } from "../premier/ui";
import "../premier/premier.css";
import "./vods.css";
import { PersonLink, Thumb } from "./parts";
import { daysBetween, playedOn } from "./time";
import type { VodIndex, VodSummary } from "./types";

const PARAM = "vods";

/** A player's VODs, one agent at a time, as a timeline from the newest game back. Shown on their profile. */
export function VodTimeline({ member, name }: { member: string; name: string }) {
  const { data, error } = useApi<VodIndex>(`/api/vods?player=${encodeURIComponent(member)}`);
  const [params, setParams] = useSearchParams();

  const agents = useMemo(() => {
    const groups = new Map<string, VodSummary[]>();
    for (const vod of data?.vods ?? []) {
      const key = vod.agent?.name ?? "Unknown agent";
      groups.set(key, [...(groups.get(key) ?? []), vod]);
    }
    // The agent with the most recent VOD first; VODs arrive newest game first.
    return [...groups].map(([agent, vods]) => ({ agent, vods })).sort((a, b) => b.vods[0]!.played_on.localeCompare(a.vods[0]!.played_on));
  }, [data]);

  if (error || !data) return null; // the rest of the profile matters more; a failed VOD list just isn't shown
  const wanted = params.get(PARAM);
  const chosen = agents.find((group) => group.agent === wanted) ?? agents[0] ?? null;
  const pick = (agent: string) =>
    setParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        next.set(PARAM, agent);
        return next;
      },
      { replace: true, preventScrollReset: true },
    );
  const own = data.viewer.member === member;
  const postLink = `/vods/new?${new URLSearchParams({ player: member, ...(chosen ? { agent: chosen.agent } : {}) })}`;

  return (
    <section className="card vod-timeline premier" id="vods" aria-label="VOD review">
      <div className="card-head">
        <h2 className="label">
          VOD review
          {chosen ? ` · ${chosen.agent} · ${plural(chosen.vods.length, "VOD")} since ${playedOn(chosen.vods[chosen.vods.length - 1]!.played_on)}` : ""}
        </h2>
        <Link to={postLink} className="btn btn-small">
          <IconPlus size={14} /> Post a VOD
        </Link>
      </div>

      {chosen ? (
        <>
          {agents.length > 1 && (
            <div className="vod-agent-tabs" role="tablist" aria-label="Agent">
              {agents.map((group) => (
                <button
                  key={group.agent}
                  type="button"
                  role="tab"
                  aria-selected={group === chosen}
                  className={group === chosen ? "on" : ""}
                  onClick={() => pick(group.agent)}
                >
                  <AgentIcon agent={group.vods[0]!.agent} size={22} />
                  <span>{group.agent}</span>
                  <span className="dim small">{group.vods.length}</span>
                </button>
              ))}
            </div>
          )}
          <ol className="vod-line" role="tabpanel" aria-label={`${name}'s ${chosen.agent} VODs, newest first`}>
            {chosen.vods.map((vod, index) => {
              const older = chosen.vods[index + 1];
              return (
                <li key={vod.id} className="vod-line-item">
                  <span className="vod-line-dot" aria-hidden="true" />
                  <time className="vod-line-date label" dateTime={vod.played_on}>
                    {playedOn(vod.played_on)}
                  </time>
                  <Link to={`/vods/${vod.id}`} className="vod-line-card">
                    <Thumb vod={vod} className="small" />
                    <span className="vod-line-text">
                      <b>{vod.title}</b>
                      <span className="dim small">
                        {vod.map ? `${vod.map.name} · ` : ""}
                        {vod.comments ? plural(vod.comments, "note") : "no notes yet"}
                        {vod.last_comment_at ? ` · last ${timeAgo(vod.last_comment_at)}` : ""}
                      </span>
                    </span>
                  </Link>
                  {vod.posted_by.member !== vod.player.member && (
                    <span className="dim small vod-line-poster">
                      Posted by <PersonLink person={vod.posted_by} />
                    </span>
                  )}
                  {older && <span className="vod-line-gap dim small">{since(daysBetween(older.played_on, vod.played_on))}</span>}
                </li>
              );
            })}
          </ol>
        </>
      ) : (
        <p className="dim small">
          {own ? "You haven't posted any VODs yet. Post one to start a timeline for that agent." : `No VODs of ${name} yet.`}
        </p>
      )}
    </section>
  );
}

function since(days: number): string {
  if (days <= 0) return "same day";
  if (days < 14) return `${plural(days, "day")} apart`;
  return `${plural(Math.round(days / 7), "week")} apart`;
}
