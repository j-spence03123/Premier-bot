import { Link } from "react-router-dom";
import { useApi } from "../../api";
import { IconBook, IconChevron, IconCrown, IconEdit, IconSearch, IconShield, IconSword, IconWarning } from "../icons";
import { usePremier } from "../state";
import { TacticalMap } from "../Tactical";
import type { Matchday as MatchdayData, Starter } from "../types";
import {
  AgentPortrait,
  AvailabilityBadge,
  AvailabilityCounts,
  AvailabilityPicker,
  Countdown,
  InsightCard,
  Loaded,
  MapBanner,
  MatchList,
  Note,
  RoleIcon,
  SideSplit,
  StatTile,
  TeamBadge,
  AgentIcon,
  fixed,
  inZone,
  pct,
} from "../ui";

export function Matchday() {
  const state = useApi<MatchdayData>("/api/premier/matchday");
  return <Loaded state={state}>{(data) => <MatchdayView data={data} reload={state.reload} />}</Loaded>;
}

function MatchdayView({ data, reload }: { data: MatchdayData; reload: () => void }) {
  const { ctx } = usePremier();
  if (!data.week || !data.window) {
    return (
      <div className="page premier">
        <h1 className="sr-only">Matchday</h1>
        <Note>No upcoming queue window. The Matchday hub fills in once the season schedule and queue times are set.</Note>
      </div>
    );
  }
  const { week, window: slot, briefing } = data;
  const ready = data.starters.filter((starter) => starter.availability === "available").length;
  const roles = new Set(data.starters.map((starter) => starter.agent?.role).filter(Boolean));
  const missingRoles = ["Controller", "Initiator", "Sentinel", "Duelist"].filter((role) => !roles.has(role));
  const onRoster = ctx.viewer.member && slot.people.some((person) => person.member === ctx.viewer.member);
  return (
    <div className="page premier">
      <MapBanner art={week.art} tall className="hero">
        <div className="md-hero">
          <div>
            <span className="label">{week.label} · Matchday</span>
            <h1 className="hero-title">{week.map}</h1>
            <p className="hero-meta">
              {inZone(slot.start, undefined, { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })}
              {data.region ? ` · ${data.region}` : ""}
            </p>
          </div>
          <div className="md-clock">
            <Countdown window={slot} className="big" />
            <span className={`queue-state ${slot.state}`}>{slot.state === "open" ? "Queue open" : slot.state === "closed" ? "Queue closed" : "Queue not open yet"}</span>
          </div>
        </div>
      </MapBanner>

      <section className="card">
        <div className="card-head">
          <h2 className="label">Lineup · {ready}/5 confirmed</h2>
          <Link to={`/premier/lineup?week=${encodeURIComponent(week.start)}`} className="btn btn-small"><IconEdit size={14} /> {ctx.viewer.manager ? "Edit lineup" : "Change my agent"}</Link>
        </div>
        {data.starters.length ? (
          <ul className="lineup-cards">
            {data.starters.map((starter) => <LineupCard key={starter.member} starter={starter} />)}
            {Array.from({ length: Math.max(0, 5 - data.starters.length) }, (_, index) => (
              <li key={`open-${index}`} className="lineup-card open-slot"><span className="dim">Open slot</span></li>
            ))}
          </ul>
        ) : (
          <p className="dim small">No agents picked for this week yet. Players pick with /assignagent on Discord, or on the lineup page.</p>
        )}
        {(missingRoles.length > 0 && data.starters.length > 0) && (
          <p className="pnote warn"><IconWarning size={15} /> No {missingRoles.join(" or ")} picked.</p>
        )}
        {data.bench.length > 0 && (
          <div className="bench-line">
            <span className="label">Bench</span>
            {data.bench.map((person) => (
              <span key={person.member} className="bench-chip">
                {person.display_name} <AvailabilityBadge status={person.availability} />
              </span>
            ))}
          </div>
        )}
      </section>

      <div className="pcols">
        <div className="pcol-main">
          {briefing && (
            <section className="card">
              <div className="card-head"><h2 className="label">Briefing · {week.map}</h2>
                <Link to={`/premier/maps/${week.art?.slug ?? ""}`} className="link-more">Map breakdown <IconChevron size={14} /></Link>
              </div>
              <div className="ptiles inner">
                <StatTile label="Record here" value={`${briefing.record.wins}–${briefing.record.losses}`} sub={`${pct(briefing.record.win_rate)} win rate`} />
                <StatTile label="Pistols" value={pct(briefing.pistols.rate)} sub={`${briefing.pistols.won}/${briefing.pistols.played} won`} />
                <StatTile label="Pistol conversion" value={pct(briefing.pistols.conversion)} sub="won the round after a pistol win" />
              </div>
              {briefing.record.matches > 0 && <SideSplit sides={briefing.sides} />}
              {briefing.best && (
                <div className="best-comp">
                  <span className="label">Best composition</span>
                  <span className="comp-agents">{briefing.best.agents.map((agent, index) => <AgentIcon key={index} agent={agent} size={30} />)}</span>
                  <span className="small">{briefing.best.wins}–{briefing.best.losses} ({pct(briefing.best.win_rate)})</span>
                  {!briefing.best.enough && <span className="caution small">Small sample</span>}
                </div>
              )}
              {briefing.note && <p className="small muted brief-note">{briefing.note}</p>}
              <h3 className="label sub-label">Recent on {week.map}</h3>
              <MatchList rows={briefing.recent} empty={`No Premier matches on ${week.map} yet.`} />
            </section>
          )}
          <InsightCard insight={briefing?.insight} title="Matchday briefing" />
          <section className="card">
            <div className="card-head">
              <h2 className="label"><IconBook size={14} /> Playbook · {week.map}</h2>
              <Link to={`/premier/playbook?map=${encodeURIComponent(week.map)}`} className="link-more">{data.strategy_count} strategies <IconChevron size={14} /></Link>
            </div>
            {data.strategies.length ? (
              <ul className="strat-previews">
                {data.strategies.slice(0, 4).map((strategy) => (
                  <li key={strategy.id}>
                    <Link to={`/premier/playbook?map=${encodeURIComponent(strategy.map)}&strategy=${strategy.id}`} className="strat-preview">
                      <TacticalMap minimap={week.art?.minimap} markers={strategy.diagram.markers} agents={[]} mapName={strategy.map} compact />
                      <span className="strat-preview-text">
                        <span className={`side-tag ${strategy.side}`}>{strategy.side === "attack" ? <IconSword size={13} /> : <IconShield size={13} />}{strategy.side === "attack" ? "Attack" : "Defence"}</span>
                        <b>{strategy.name}</b>
                        <span className="dim small clamp-2">{strategy.objective}</span>
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="dim small">No strategies for {week.map} yet.</p>
            )}
          </section>
        </div>
        <aside className="pcol-side">
          <section className="card">
            <div className="card-head"><h2 className="label">Your availability</h2></div>
            {onRoster ? <AvailabilityPicker window={slot} onSaved={reload} /> : <p className="dim small">Only players on the Premier roster answer.</p>}
            <div className="avail-sum"><AvailabilityCounts window={slot} /></div>
            <ul className="people">
              {slot.people.map((person) => (
                <li key={person.member}><span>{person.display_name}</span><AvailabilityBadge status={person.status} /></li>
              ))}
            </ul>
          </section>
          <section className="card">
            <div className="card-head"><h2 className="label">Scouting</h2></div>
            {briefing?.opponents.length ? (
              <ul className="opp-mini">
                {briefing.opponents.slice(0, 4).map((team) => (
                  <li key={`${team.name}#${team.tag}`}>
                    <Link to={`/premier/scout?team=${encodeURIComponent(`${team.name}#${team.tag ?? ""}`.toLowerCase())}`}>
                      <TeamBadge team={team} size={24} /> {team.name}
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="dim small">Opponents aren't known before the match. Scout a team you expect to meet.</p>
            )}
            <Link to="/premier/scout" className="btn"><IconSearch size={15} /> Scout a team</Link>
          </section>
        </aside>
      </div>
    </div>
  );
}

function LineupCard({ starter }: { starter: Starter }) {
  return (
    <li className={`lineup-card ${starter.availability ?? "none"}`}>
      <AgentPortrait agent={starter.agent} />
      <div className="lineup-card-body">
        <Link to={`/premier/player/${starter.member}`} className="lineup-name">
          {starter.captain && <IconCrown size={14} className="gold" title="Captain" />}
          {starter.display_name}
        </Link>
        <span className="lineup-agent"><RoleIcon agent={starter.agent} /> {starter.agent?.name ?? "No agent"}</span>
        <span className="small dim num">{starter.acs ?? "–"} ACS · {fixed(starter.kd)} K/D</span>
        <AvailabilityBadge status={starter.availability} />
      </div>
    </li>
  );
}
