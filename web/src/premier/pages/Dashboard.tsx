import { Link } from "react-router-dom";
import { useApi } from "../../api";
import { IconBolt, IconCalendar, IconChevron, IconTrophy } from "../icons";
import { usePremier } from "../state";
import type { Dashboard as DashboardData } from "../types";
import {
  AvailabilityBadge,
  AvailabilityCounts,
  Countdown,
  Form,
  InsightCard,
  Loaded,
  MapBanner,
  MatchList,
  SideSplit,
  StatTile,
  TeamBadge,
  inZone,
  pct,
} from "../ui";

export function Dashboard() {
  const { stageQuery } = usePremier();
  const state = useApi<DashboardData>(`/api/premier/dashboard${stageQuery}`);
  return <Loaded state={state}>{(data) => <DashboardView data={data} />}</Loaded>;
}

function DashboardView({ data }: { data: DashboardData }) {
  const { ctx } = usePremier();
  const team = ctx.team;
  const qual = data.qualification;
  const record = data.record;
  return (
    <div className="page premier">
      <MapBanner art={data.hero?.map} tall className="hero">
        <div className="hero-team">
          <TeamBadge team={team ? { name: team.name, tag: team.tag, icon: team.icon } : null} size={72} />
          <div>
            <span className="label">{data.stage?.label ?? "Premier"}{data.hero?.week ? ` · ${data.hero.week}` : ""}</span>
            <h1 className="hero-title">{team?.name ?? "Your Premier team"}{team?.tag && <span className="hero-tag"> #{team.tag}</span>}</h1>
            <p className="hero-meta">
              {[team?.division ?? data.stage?.division, team?.region].filter(Boolean).join(" · ") || "Division unknown"}
            </p>
          </div>
        </div>
        {qual && qual.points != null && qual.required != null && (
          <div className="qual" aria-label="Playoff qualification">
            <div className="qual-top">
              <span className="label">Premier points</span>
              <b className="num qual-points">{qual.points}<span className="dim">/{qual.required}</span></b>
            </div>
            <span className="qual-bar" role="progressbar" aria-valuemin={0} aria-valuemax={qual.required} aria-valuenow={qual.points} aria-label="Points towards playoffs">
              <span style={{ width: `${qual.progress ?? 0}%` }} className={qual.qualified ? "done" : ""} />
            </span>
            <span className="small">
              {qual.qualified ? (
                <span className="green"><IconTrophy size={14} /> Qualified for playoffs</span>
              ) : (
                <><b className="num">{qual.needed}</b> more points to qualify for playoffs</>
              )}
            </span>
          </div>
        )}
      </MapBanner>

      <div className="ptiles">
        <StatTile label="Standing" value={team?.place ? `#${team.place}` : "–"} sub={team?.division ?? data.stage?.division ?? undefined} />
        <StatTile label="Record" value={`${record.wins}–${record.losses}${record.draws ? `–${record.draws}` : ""}`} sub={`${pct(record.win_rate)} win rate`} />
        <StatTile
          label="Round difference"
          value={typeof record.round_diff === "number" ? (record.round_diff > 0 ? `+${record.round_diff}` : `${record.round_diff}`) : "–"}
          tone={record.round_diff && record.round_diff > 0 ? "green" : record.round_diff && record.round_diff < 0 ? "red" : undefined}
          sub={record.rounds_won !== undefined ? `${record.rounds_won}–${record.rounds_lost} rounds` : undefined}
        />
        <div className="ptile">
          <span className="label">Last five</span>
          <Form results={(record.results ?? []).slice(0, 5)} label="Last five results" />
        </div>
      </div>

      <div className="pcols">
        <div className="pcol-main">
          <section className="card">
            <div className="card-head">
              <h2 className="label">Recent matches</h2>
              <Link to="/premier/history" className="link-more">All matches <IconChevron size={14} /></Link>
            </div>
            <MatchList rows={data.recent} empty="No Premier matches in this stage yet." />
          </section>
          <section className="card">
            <div className="card-head"><h2 className="label">Rounds by side</h2></div>
            {record.matches ? <SideSplit sides={data.sides} /> : <p className="dim small">Side win rates appear after the first match.</p>}
          </section>
          <InsightCard insight={data.insight} title="Stage insight" />
        </div>
        <aside className="pcol-side">
          <NextMatch data={data} />
        </aside>
      </div>
    </div>
  );
}

function NextMatch({ data }: { data: DashboardData }) {
  const next = data.next;
  if (!next) {
    return (
      <section className="card">
        <div className="card-head"><h2 className="label">Next match</h2></div>
        <p className="dim small">No upcoming queue windows. Managers set the season's weeks with the bot's /season command and queue times with /setschedule.</p>
        <Link to="/premier/schedule" className="btn"><IconCalendar size={15} /> Schedule</Link>
      </section>
    );
  }
  const { week, window } = next;
  return (
    <section className="card next-card">
      <MapBanner art={week.art} className="next-art">
        <span className="label">{week.label}</span>
        <b className="next-map">{week.map}</b>
      </MapBanner>
      <div className="next-body">
        <Countdown window={window} />
        <p className="small muted">{inZone(window.start, undefined, { weekday: "long", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</p>
        <div className="next-avail">
          <span className="label">Availability</span>
          <AvailabilityCounts window={window} />
        </div>
        {window.mine !== undefined && (
          <p className="small">You: <AvailabilityBadge status={window.mine} /></p>
        )}
        <div className="next-actions">
          <Link to="/premier/matchday" className="btn btn-primary"><IconBolt size={15} /> Open Matchday</Link>
          <Link to="/premier/schedule" className="btn"><IconCalendar size={15} /> Schedule</Link>
        </div>
      </div>
    </section>
  );
}
