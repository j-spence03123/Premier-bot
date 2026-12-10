import { Link } from "react-router-dom";
import { useApi } from "../api";
import { Problem } from "../components/Problem";
import { AgentIcon, Empty, KDA, Loading, MapThumb, Panel, PlayerLink, RankBadge, ResultTag, RRChange, SampleNote, StatTile } from "../components/ui";
import { dateRange, dateTime, plural, timeAgo } from "../format";
import type { MatchSummary, Overview as OverviewData, RankChange, SquadForm } from "../types";

export function Overview() {
  const { data, error, loading, reload } = useApi<OverviewData>("/api/overview");
  if (error && !data) return <Problem error={error} reload={reload} />;
  if (!data) return <Loading label="Loading the overview" />;

  return (
    <div className={`page ${loading ? "refreshing" : ""}`}>
      <header className="page-head">
        <div>
          <p className="eyebrow">Squad overview</p>
          <h1>Recent form</h1>
        </div>
        {data.form && (
          <SampleNote>
            Last {plural(data.form.sample, "squad match", "squad matches")} · {dateRange(data.form.from, data.form.to)}
          </SampleNote>
        )}
      </header>

      {data.form ? <FormTiles form={data.form} /> : null}

      <div className="split">
        <Panel title="Recent matches" note="Competitive games with at least one registered player. Each match is listed once.">
          {data.matches.length ? (
            <ol className="feed">
              {data.matches.map((match) => (
                <FeedItem key={match.id} match={match} />
              ))}
            </ol>
          ) : (
            <Empty title="No squad matches stored yet">Matches appear here after the next sync once someone plays.</Empty>
          )}
        </Panel>
        <Panel title="Rank changes" note="From the RR history stored for each account.">
          <RankChanges changes={data.rank_changes} />
        </Panel>
      </div>
    </div>
  );
}

function FormTiles({ form }: { form: SquadForm }) {
  const decided = form.wins + form.losses;
  return (
    <div className="tiles">
      <StatTile
        label="Record"
        value={
          <>
            {form.wins}–{form.losses}
            {form.other ? <span className="stat-small"> ({form.other} other)</span> : null}
          </>
        }
        detail={decided ? `${Math.round((100 * form.wins) / decided)}% win rate` : "No decided games"}
      />
      <StatTile
        label="Current streak"
        value={form.streak ? <span className="streak"><ResultTag result={form.streak.result} /> {form.streak.count}</span> : "–"}
        detail={form.streak ? `${plural(form.streak.count, form.streak.result === "win" ? "win" : "loss", form.streak.result === "win" ? "wins" : "losses")} in a row` : undefined}
      />
      <StatTile label="Average ACS" value={form.avg_acs ?? "–"} detail="Across every squad player in these matches" />
      <StatTile
        label="Top performer"
        value={form.top ? <PlayerLink player={form.top.player} /> : "–"}
        detail={form.top ? `${form.top.acs} ACS over ${plural(form.top.games, "game")}` : "Needs 3+ games in the sample"}
      />
      <StatTile label="Most played map" value={form.top_map.name} detail={plural(form.top_map.games, "game")} />
    </div>
  );
}

function FeedItem({ match }: { match: MatchSummary }) {
  return (
    <li className={`feed-item outcome-${match.result ?? "none"}`}>
      <Link to={`/matches/${match.id}`} className="feed-head" aria-label={`${match.map.name} match, ${dateTime(match.started_at)}`}>
        <MapThumb map={match.map} />
        <span className="feed-result">
          <ResultTag result={match.result} />
          <span className="score">
            {match.score ? `${match.score.us}–${match.score.them}` : "Score unavailable"}
          </span>
        </span>
        <span className="feed-meta">
          <time dateTime={match.started_at} title={dateTime(match.started_at)}>{timeAgo(match.started_at)}</time>
          {!match.has_detail && <span className="chip chip-quiet">no scoreboard</span>}
          {match.split && <span className="chip chip-quiet" title="Registered players were on both teams">both teams</span>}
        </span>
      </Link>
      <ul className="feed-squad">
        {match.squad.map((line) => (
          <li key={line.player.account} className="feed-line">
            <AgentIcon agent={line.agent} size={28} />
            <PlayerLink player={line.player} />
            <KDA k={line.k} d={line.d} a={line.a} />
            <span className="feed-acs">
              <span className="num-strong">{line.acs ?? "–"}</span> <span className="muted">ACS</span>
            </span>
            <RRChange value={line.rr_change} />
          </li>
        ))}
      </ul>
    </li>
  );
}

function RankChanges({ changes }: { changes: RankChange[] }) {
  if (!changes.length) return <Empty title="No rank changes in the stored history" />;
  return (
    <ul className="rank-changes">
      {changes.map((change) => (
        <li key={`${change.player.account}-${change.match_id}`} className={`rank-change rank-change-${change.direction}`}>
          <PlayerLink player={change.player} />
          <span className="rank-change-tiers">
            <RankBadge tier={change.from} size="sm" />
            <span className="rank-arrow" aria-label={change.direction === "up" ? "ranked up to" : "ranked down to"}>
              {change.direction === "up" ? "▲" : "▼"}
            </span>
            <RankBadge tier={change.to} size="sm" />
          </span>
          <span className="muted small">
            {change.direction === "up" ? "Ranked up" : "Ranked down"} · <time dateTime={change.date}>{timeAgo(change.date)}</time>
          </span>
        </li>
      ))}
    </ul>
  );
}
