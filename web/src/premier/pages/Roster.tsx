import { useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../../api";
import { Img } from "../../components/ui";
import { IconCrown, IconEdit } from "../icons";
import { postJson, usePremier } from "../state";
import type { RosterCard, RosterPage } from "../types";
import {
  AgentPortrait,
  AvailabilityBadge,
  AvailabilityCounts,
  AvailabilityPicker,
  Countdown,
  Loaded,
  MapBanner,
  Note,
  PageHead,
  RoleIcon,
  fixed,
  inZone,
} from "../ui";

export function Roster() {
  const { stageQuery } = usePremier();
  const state = useApi<RosterPage>(`/api/premier/roster${stageQuery}`);
  return <Loaded state={state}>{(data) => <RosterView data={data} reload={state.reload} />}</Loaded>;
}

function RosterView({ data, reload }: { data: RosterPage; reload: () => void }) {
  const { ctx } = usePremier();
  const [error, setError] = useState<string | null>(null);
  const setCaptain = async (member: string | null) => {
    setError(null);
    try {
      await postJson("/api/premier/config", { captain: member }, ctx.csrf);
      reload();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Couldn't save.");
    }
  };
  const onRoster = [...data.starters, ...data.substitutes].some((person) => person.member === ctx.viewer.member);
  return (
    <div className="page premier">
      <PageHead kicker={`${data.stage?.label ?? "All stages"}${data.week ? ` · ${data.week.label}, ${data.week.map}` : ""}`} title="Roster">
        <Link to={data.week ? `/premier/lineup?week=${encodeURIComponent(data.week.start)}` : "/premier/lineup"} className="btn">
          <IconEdit size={15} /> {ctx.viewer.manager ? "Lineup builder" : "Lineup"}
        </Link>
      </PageHead>
      {error && <p className="form-error" role="alert">{error}</p>}
      {!data.starters.length && !data.substitutes.length && (
        <Note>Nobody on the Premier roster is linked on the site yet. Players link their Riot account with the bot's /register command.</Note>
      )}
      {data.starters.length > 0 && (
        <section>
          <h2 className="label section-label">Starting five{data.week ? ` · ${data.week.map}` : ""}</h2>
          <ul className="roster-cards">
            {data.starters.map((person) => (
              <PlayerCard key={person.member} person={person} manager={ctx.viewer.manager} onCaptain={setCaptain} />
            ))}
          </ul>
        </section>
      )}
      {data.substitutes.length > 0 && (
        <section>
          <h2 className="label section-label">Substitutes</h2>
          <ul className="roster-cards subs">
            {data.substitutes.map((person) => (
              <PlayerCard key={person.member} person={person} manager={ctx.viewer.manager} onCaptain={setCaptain} />
            ))}
          </ul>
        </section>
      )}
      {data.unlinked.length > 0 && (
        <p className="dim small">
          Also on the Premier roster but not linked on the site: {data.unlinked.map((person) => `${person.name}${person.tag ? `#${person.tag}` : ""}`).join(", ")}.
        </p>
      )}
      {data.next && (
        <section className="card next-queue">
          <MapBanner art={data.next.week.art} className="next-art">
            <span className="label">Next queue · {data.next.week.label}</span>
            <b className="next-map">{data.next.week.map}</b>
          </MapBanner>
          <div className="next-queue-body">
            <div>
              <Countdown window={data.next.window} />
              <p className="small muted">{inZone(data.next.window.start, undefined, { weekday: "long", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</p>
              <AvailabilityCounts window={data.next.window} />
            </div>
            {onRoster && <AvailabilityPicker window={data.next.window} onSaved={reload} />}
          </div>
        </section>
      )}
    </div>
  );
}

function PlayerCard({ person, manager, onCaptain }: { person: RosterCard; manager: boolean; onCaptain: (member: string | null) => void }) {
  return (
    <li className={`roster-card ${person.starter ? "starter" : "sub"}`}>
      <Link to={`/premier/player/${person.member}`} className="roster-card-link" aria-label={`${person.display_name}'s Premier profile`}>
        <AgentPortrait agent={person.agent} />
        <div className="roster-card-shade" aria-hidden="true" />
      </Link>
      <div className="roster-card-body">
        <div className="roster-card-name">
          {person.captain && <IconCrown size={15} className="gold" title="Captain" />}
          <Link to={`/premier/player/${person.member}`}>{person.display_name}</Link>
          {person.rank?.tier?.icon && <Img src={person.rank.tier.icon} alt={person.rank.tier.name ?? "Rank"} className="roster-rank" />}
        </div>
        <span className="roster-agent">
          <RoleIcon agent={person.agent} /> {person.agent?.name ?? (person.starter ? "No agent picked" : "Substitute")}
          {person.role && <span className="dim"> · {person.role}</span>}
        </span>
        <span className="small num">
          {person.matches ? <><b>{person.acs ?? "–"}</b> ACS · <b>{fixed(person.kd)}</b> K/D · {person.matches} {person.matches === 1 ? "match" : "matches"}</> : <span className="dim">No Premier matches in this stage</span>}
        </span>
        {person.starter && <AvailabilityBadge status={person.availability} />}
        {manager && (
          <button type="button" className="link-button small" onClick={() => onCaptain(person.captain ? null : person.member)}>
            {person.captain ? "Remove captain" : "Make captain"}
          </button>
        )}
      </div>
    </li>
  );
}
