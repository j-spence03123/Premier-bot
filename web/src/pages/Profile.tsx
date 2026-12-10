import { Fragment, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useApi } from "../api";
import { Problem } from "../components/Problem";
import { RankChart } from "../components/RankChart";
import { AgentIcon, Empty, KDA, Loading, Panel, RankBadge, ResultTag, RRChange, SampleNote, StatTile } from "../components/ui";
import { dateRange, dateTime, kd, num, plural, seasonLabel, shortDate, signed, slotLabels, timeAgo } from "../format";
import type { HistoryMatch, PlayerForm, Profile as ProfileData, Rank } from "../types";

type ResultFilter = "all" | "win" | "loss";

export function Profile() {
  const { member, account } = useParams();
  const path = `/api/players/${encodeURIComponent(member ?? "")}${account ? `/${encodeURIComponent(account)}` : ""}`;
  const { data, error, loading, reload } = useApi<ProfileData>(path);
  const navigate = useNavigate();

  if (error && (!data || error.status === 404)) return <Problem error={error} reload={reload} />;
  if (!data) return <Loading label="Loading the profile" />;

  const labels = slotLabels(data.accounts);
  const index = Math.max(0, data.accounts.findIndex((item) => item.account === data.selected));
  const selected = data.accounts[index];

  return (
    <div className={`page ${loading ? "refreshing" : ""}`}>
      <header className="profile-head">
        <span className="monogram monogram-lg" aria-hidden="true">{data.member.display_name.slice(0, 1).toLocaleUpperCase()}</span>
        <div className="profile-title">
          <p className="eyebrow">{labels[index]} account</p>
          <h1>{data.member.display_name}</h1>
          <p className="riot-id">
            {selected?.riot_id}
            {selected?.region && <span className="chip chip-quiet">{selected.region.toUpperCase()}</span>}
          </p>
        </div>
        {data.accounts.length > 1 && (
          <nav className="segmented segmented-lg" aria-label="Switch account">
            {data.accounts.map((item, position) => (
              <button
                key={item.account}
                type="button"
                aria-pressed={item.account === data.selected}
                className={item.account === data.selected ? "selected" : ""}
                onClick={() => navigate(`/players/${data.member.slug}/${item.account}`)}
              >
                <span>{labels[position]}</span>
                <span className="segmented-sub">{item.riot_id}</span>
              </button>
            ))}
          </nav>
        )}
      </header>

      <div className="profile-top">
        <RankPanel rank={data.rank} />
        <FormPanel form={data.form} />
      </div>

      <Panel title="Rank history" note="Rank rating after each competitive game the bot has stored for this account.">
        <RankChart points={data.rank_history} />
      </Panel>

      <MatchHistory key={data.selected} matches={data.matches} totals={data.totals} />
    </div>
  );
}

function RankPanel({ rank }: { rank: Rank | null }) {
  return (
    <Panel title="Rank" className="rank-panel" note={rank?.updated_at ? `Checked ${timeAgo(rank.updated_at)}` : undefined}>
      {rank ? (
        <div className="rank-block">
          <RankBadge tier={rank.tier} size="lg" />
          <dl className="facts">
            <div>
              <dt>RR</dt>
              <dd>{rank.tier && rank.tier.id >= 3 ? `${num(rank.rr)} / 100` : "–"}</dd>
            </div>
            <div>
              <dt>Last game</dt>
              <dd><RRChange value={rank.last_change} /></dd>
            </div>
            <div>
              <dt>Peak</dt>
              <dd>
                {rank.peak ? (
                  <>
                    <RankBadge tier={rank.peak} size="sm" />
                    {rank.peak.season && <span className="peak-season">{seasonLabel(rank.peak.season)}</span>}
                  </>
                ) : (
                  "Unavailable"
                )}
              </dd>
            </div>
          </dl>
          {rank.tier && rank.tier.id >= 3 && typeof rank.rr === "number" && (
            <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={rank.rr} aria-label="RR towards the next rank">
              <span style={{ width: `${Math.min(100, Math.max(0, rank.rr))}%` }} />
            </div>
          )}
          {rank.games_needed ? <p className="muted small">{plural(rank.games_needed, "more game")} needed for a rank.</p> : null}
        </div>
      ) : (
        <Empty title="Rank unavailable">The bot couldn't fetch this account's rank yet. It tries again every sync.</Empty>
      )}
    </Panel>
  );
}

function FormPanel({ form }: { form: PlayerForm | null }) {
  if (!form) {
    return (
      <Panel title="Recent form" className="form-panel">
        <Empty title="No stored matches for this account" />
      </Panel>
    );
  }
  return (
    <Panel
      title="Recent form"
      className="form-panel"
      note={<SampleNote>Last {plural(form.sample, "match", "matches")} · {dateRange(form.from, form.to)}</SampleNote>}
    >
      <ol className="form-strip" aria-label={`Results, newest first: ${form.wins} wins, ${form.losses} losses`}>
        {form.results.map((result, index) => (
          <li key={index}><ResultTag result={result} /></li>
        ))}
      </ol>
      <div className="tiles tiles-tight">
        <StatTile label="Record" value={`${form.wins}–${form.losses}`} />
        <StatTile label="K/D" value={form.kd ?? "–"} detail={`${form.kills} / ${form.deaths} / ${form.assists}`} />
        <StatTile label="ACS" value={num(form.acs)} />
        <StatTile label="ADR" value={num(form.adr)} />
        <StatTile label="HS%" value={num(form.hs, "%")} />
        <StatTile label="Net RR" value={signed(form.rr_net)} detail={form.rr_games < form.sample ? `${form.rr_games} of ${form.sample} games have RR data` : undefined} />
      </div>
    </Panel>
  );
}

function MatchHistory({ matches, totals }: { matches: HistoryMatch[]; totals: ProfileData["totals"] }) {
  const [result, setResult] = useState<ResultFilter>("all");
  const [map, setMap] = useState("");
  const [agent, setAgent] = useState("");
  const [open, setOpen] = useState<string | null>(null);

  const maps = useMemo(() => [...new Set(matches.map((match) => match.map.name))].sort(), [matches]);
  const agents = useMemo(() => [...new Set(matches.map((match) => match.agent?.name).filter((name): name is string => !!name))].sort(), [matches]);
  const shown = matches.filter(
    (match) => (result === "all" || match.result === result) && (!map || match.map.name === map) && (!agent || match.agent?.name === agent),
  );
  const filtered = result !== "all" || map || agent;

  return (
    <Panel
      title="Match history"
      note={
        <SampleNote>
          {totals.matches
            ? `${plural(totals.matches, "stored match", "stored matches")} · ${dateRange(totals.from, totals.to)}${totals.matches >= totals.limit ? ` (newest ${totals.limit})` : ""}`
            : "No stored matches"}
        </SampleNote>
      }
    >
      <div className="filters" role="group" aria-label="Filter matches">
        <div className="segmented" role="radiogroup" aria-label="Result">
          {(["all", "win", "loss"] as const).map((value) => (
            <button key={value} type="button" role="radio" aria-checked={result === value} className={result === value ? "selected" : ""} onClick={() => setResult(value)}>
              {value === "all" ? "All" : value === "win" ? "Wins" : "Losses"}
            </button>
          ))}
        </div>
        <label className="select">
          <span>Map</span>
          <select value={map} onChange={(event) => setMap(event.target.value)}>
            <option value="">All maps</option>
            {maps.map((name) => <option key={name}>{name}</option>)}
          </select>
        </label>
        <label className="select">
          <span>Agent</span>
          <select value={agent} onChange={(event) => setAgent(event.target.value)}>
            <option value="">All agents</option>
            {agents.map((name) => <option key={name}>{name}</option>)}
          </select>
        </label>
        {filtered && (
          <span className="muted small" role="status">
            Showing {shown.length} of {matches.length}
          </span>
        )}
      </div>

      {shown.length ? (
        <div className="table-wrap">
          <table className="table history">
            <thead>
              <tr>
                <th scope="col">Result</th>
                <th scope="col">Map</th>
                <th scope="col">Agent</th>
                <th scope="col" className="num">Score</th>
                <th scope="col" className="num">K / D / A</th>
                <th scope="col" className="num extra">K/D</th>
                <th scope="col" className="num extra">ACS</th>
                <th scope="col" className="num extra">ADR</th>
                <th scope="col" className="num extra">HS%</th>
                <th scope="col" className="num extra">RR</th>
                <th scope="col" className="extra">Played</th>
                <th scope="col" className="toggle-col"><span className="sr-only">More</span></th>
              </tr>
            </thead>
            <tbody>
              {shown.map((match) => (
                <Fragment key={match.id}>
                  <tr className={`row-${match.result ?? "none"}`}>
                    <td><ResultTag result={match.result} /></td>
                    <td>
                      <Link to={`/matches/${match.id}`} className="row-link">{match.map.name}</Link>
                    </td>
                    <td>
                      <span className="agent-cell">
                        <AgentIcon agent={match.agent} size={26} />
                        <span className="extra-inline">{match.agent?.name ?? "–"}</span>
                      </span>
                    </td>
                    <td className="num score">{match.score ? `${match.score.us}–${match.score.them}` : "–"}</td>
                    <td className="num"><KDA k={match.k} d={match.d} a={match.a} /></td>
                    <td className="num extra">{kd(match.k, match.d)}</td>
                    <td className="num extra">{num(match.acs)}</td>
                    <td className="num extra">{num(match.adr)}</td>
                    <td className="num extra">{num(match.hs, "%")}</td>
                    <td className="num extra"><RRChange value={match.rr_change} /></td>
                    <td className="extra"><time dateTime={match.started_at} title={dateTime(match.started_at)}>{shortDate(match.started_at)}</time></td>
                    <td className="toggle-col">
                      <button type="button" className="row-toggle" aria-expanded={open === match.id} aria-label="Show match stats" onClick={() => setOpen(open === match.id ? null : match.id)}>
                        {open === match.id ? "−" : "+"}
                      </button>
                    </td>
                  </tr>
                  {open === match.id && (
                    <tr className="row-detail">
                      <td colSpan={12}>
                        <dl className="facts facts-inline">
                          <div><dt>K/D</dt><dd>{kd(match.k, match.d)}</dd></div>
                          <div><dt>ACS</dt><dd>{num(match.acs)}</dd></div>
                          <div><dt>ADR</dt><dd>{num(match.adr)}</dd></div>
                          <div><dt>HS%</dt><dd>{num(match.hs, "%")}</dd></div>
                          <div><dt>RR</dt><dd><RRChange value={match.rr_change} /></dd></div>
                          <div><dt>Played</dt><dd>{dateTime(match.started_at)}</dd></div>
                        </dl>
                        <Link to={`/matches/${match.id}`} className="button button-quiet">
                          {match.has_detail ? "Open scoreboard" : "Open match"}
                        </Link>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty title={matches.length ? "No matches fit these filters" : "No stored matches for this account"} />
      )}
    </Panel>
  );
}
