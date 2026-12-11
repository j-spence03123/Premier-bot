import { useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useApi } from "../api";
import { Problem } from "../components/Problem";
import { RankChart } from "../components/RankChart";
import { AgentIcon, Bar, Card, Chips, Empty, KD, Loading, Pill, RankIcon, resultKind, RRChange, Stat } from "../components/ui";
import { average, byDay, clock, dateRange, dayKey, shortDate, largeIcon, num, plural, seasonLabel, signed, slotLabels, timeAgo } from "../format";
import type { Act, ActPeak, HistoryMatch, PlayerForm, Profile as ProfileData, Rank } from "../types";

type ResultFilter = "all" | "win" | "loss";
const FORM_SAMPLE = 10;
const HISTORY_PAGE = 100;
const ACT_TILES = 6;
const ALL = "all";

export function Profile() {
  const { member, account } = useParams();
  const path = `/api/players/${encodeURIComponent(member ?? "")}${account ? `/${encodeURIComponent(account)}` : ""}`;
  const { data, error, loading, reload } = useApi<ProfileData>(path);
  const [params, setParams] = useSearchParams();

  if (error && (!data || error.status === 404)) return <Problem error={error} reload={reload} />;
  if (!data) return <Loading label="Loading the profile" />;

  const labels = slotLabels(data.accounts);
  const selected = data.accounts.find((item) => item.account === data.selected) ?? data.accounts[0];
  const [name, tag] = (selected?.riot_id ?? data.member.display_name).split("#");

  // The newest act with games is shown first; ?act=all, or an act the calendar doesn't know, shows everything.
  const wanted = params.get("act");
  const latest = data.acts.find((item) => item.games > 0) ?? null;
  const act = wanted === ALL ? null : wanted ? (data.acts.find((item) => item.id === wanted) ?? null) : latest;
  const matches = act ? data.matches.filter((match) => match.act === act.id) : data.matches;
  const points = act ? data.rank_history.filter((point) => point.act === act.id) : data.rank_history;
  const pick = (id: string) => setParams(id === latest?.id ? {} : { act: id }, { replace: true });

  return (
    <div className={`page ${loading ? "refreshing" : ""}`}>
      <div className="head-row">
        <nav className="label crumbs" aria-label="Breadcrumb">
          <Link to="/players">Players</Link> / <span>{data.member.display_name}</span>
        </nav>
        {data.accounts.length > 1 && (
          <nav className="acct-switch" aria-label="Switch account">
            {data.accounts.map((item, position) => (
              <Link key={item.account} to={`/players/${data.member.slug}/${item.account}${params.get("act") ? `?act=${params.get("act")}` : ""}`} className={item.account === data.selected ? "on" : ""} aria-current={item.account === data.selected ? "page" : undefined}>
                {labels[position]}
                <small>{item.riot_id}</small>
              </Link>
            ))}
          </nav>
        )}
      </div>

      {data.acts.length > 0 && <ActPicker acts={data.acts} selected={act} total={data.matches.length} onPick={pick} />}

      <div className="row-2">
        <RankCard rank={data.rank} name={name ?? ""} tag={tag} region={selected?.region ?? null} memberName={data.member.display_name} />
        <RecordCard totals={data.totals} matches={matches} act={act} peak={act ? (data.act_peaks.find((item) => item.id === act.id) ?? null) : null} />
      </div>

      {matches.length > 0 && <FormStrip form={formOf(matches.slice(0, FORM_SAMPLE))} />}

      <Card label={act ? `Rank history · ${act.name}` : "Rank history"}>
        <RankChart points={points} />
      </Card>

      {data.act_peaks.length > 0 && <ActPeaks key={data.selected} peaks={data.act_peaks} acts={data.acts} selected={act?.id ?? null} onPick={pick} />}

      <MatchHistory key={`${data.selected}-${act?.id ?? ALL}`} matches={matches} totals={data.totals} act={act} />
    </div>
  );
}

/** Every act in the calendar, newest first and grouped by episode, plus all of them together. */
function ActPicker({ acts, selected, total, onPick }: { acts: Act[]; selected: Act | null; total: number; onPick: (id: string) => void }) {
  const episodes: { name: string; acts: Act[] }[] = [];
  for (const item of acts) {
    const name = item.episode ?? "Other acts";
    const last = episodes[episodes.length - 1];
    if (last && last.name === name) last.acts.push(item);
    else episodes.push({ name, acts: [item] });
  }
  const games = (count: number) => (count ? plural(count, "game") : "no games");
  return (
    <label className="act-row">
      <span className="label">Season</span>
      <span className="select act-select">
        <select value={selected?.id ?? ALL} onChange={(event) => onPick(event.target.value)}>
          <option value={ALL}>All acts · {games(total)}</option>
          {episodes.map((episode) => (
            <optgroup key={episode.name} label={episode.name}>
              {episode.acts.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.act && item.episode ? `${item.episode} · ${item.act}` : item.name} · {games(item.games)}
                  {item.current ? " · current" : ""}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </span>
      {selected && <span className="muted small">{dateRange(selected.start, selected.end)}</span>}
    </label>
  );
}

/** Recent form over these matches (newest first), worked out the same way as the server's player form. */
function formOf(matches: HistoryMatch[]): PlayerForm {
  const sum = (pick: (match: HistoryMatch) => number | null) => matches.reduce((total, match) => total + (pick(match) ?? 0), 0);
  const kills = sum((match) => match.k);
  const deaths = sum((match) => match.d);
  const rr = matches.map((match) => match.rr_change).filter((value): value is number => typeof value === "number");
  return {
    sample: matches.length,
    from: matches[matches.length - 1]?.started_at ?? "",
    to: matches[0]?.started_at ?? "",
    results: matches.map((match) => match.result),
    wins: matches.filter((match) => match.result === "win").length,
    losses: matches.filter((match) => match.result === "loss").length,
    kd: deaths ? Math.round((100 * kills) / deaths) / 100 : null,
    kills,
    deaths,
    assists: sum((match) => match.a),
    acs: average(matches.map((match) => match.acs)),
    adr: average(matches.map((match) => match.adr)),
    hs: average(matches.map((match) => match.hs)),
    rr_net: rr.length ? rr.reduce((total, value) => total + value, 0) : null,
    rr_games: rr.length,
  };
}

function RankCard({ rank, name, tag, region, memberName }: { rank: Rank | null; name: string; tag?: string; region: string | null; memberName: string }) {
  const tier = rank?.tier ?? null;
  const ranked = !!tier && tier.id >= 3;
  const peak = rank?.peak;
  const notes = [
    peak ? `Peak ${peak.name ?? "unknown"}${peak.season ? ` · ${seasonLabel(peak.season)}` : ""}` : null,
    region ? region.toUpperCase() : null,
    rank?.updated_at ? `checked ${timeAgo(rank.updated_at)}` : null,
  ].filter(Boolean);
  return (
    <section className="card prof-head">
      <RankIcon tier={tier ? { ...tier, icon: largeIcon(tier.icon) } : null} />
      <div className="prof-main">
        <h1 className="prof-name">
          {name}
          {tag && <span>#{tag}</span>}
          <span className="sr-only"> ({memberName})</span>
        </h1>
        {rank ? (
          <div className="prof-rank">
            <span>
              {tier?.name ?? "Unranked"}
              {ranked && typeof rank.rr === "number" ? ` · ${rank.rr} RR` : ""}
            </span>
            {ranked && typeof rank.rr === "number" && <Bar value={rank.rr} max={100} label="RR towards the next rank" />}
          </div>
        ) : (
          <div className="prof-rank muted">Rank unavailable</div>
        )}
        <div className="muted small prof-notes">
          {notes.join(" · ")}
          {rank?.games_needed ? ` · ${plural(rank.games_needed, "more game")} needed for a rank` : ""}
        </div>
      </div>
    </section>
  );
}

function actLabel(item: ActPeak): string {
  return item.name ?? (item.short ? seasonLabel(item.short) : "Unknown act");
}

/** Every act's peak as a tile, newest first; a tile for an act in the calendar picks that act. */
function ActPeaks({ peaks, acts, selected, onPick }: { peaks: ActPeak[]; acts: Act[]; selected: string | null; onPick: (id: string) => void }) {
  const [all, setAll] = useState(false);
  const known = new Set(acts.map((item) => item.id));
  const current = acts.find((item) => item.current)?.id;
  const shown = all ? peaks : peaks.slice(0, ACT_TILES);
  return (
    <Card
      label="Peak rank by act"
      actions={
        peaks.length > ACT_TILES && (
          <button type="button" className="link-button" onClick={() => setAll(!all)}>
            {all ? "Show fewer" : `Show all ${peaks.length} acts`}
          </button>
        )
      }
    >
      <ul className="act-peaks">
        {shown.map((item) => {
          const games = typeof item.games === "number" && item.games > 0 ? item.games : null;
          const facts = [
            games !== null ? `${typeof item.wins === "number" ? `${item.wins}W · ` : ""}${plural(games, "game")}` : null,
            item.final && item.final.id !== item.peak.id ? `${item.id === current ? "now" : "ended"} ${item.final.name ?? "unknown"}` : null,
          ].filter(Boolean);
          const body = (
            <>
              <span className="label">{actLabel(item)}</span>
              <span className="act-tile-rank">
                <RankIcon tier={{ ...item.peak, icon: largeIcon(item.peak.icon) }} className="rank-icon act-icon" />
                <span>
                  <b>{item.peak.name ?? "Unknown rank"}</b>
                  {typeof item.peak.rr === "number" && <small>{item.peak.rr} RR</small>}
                </span>
              </span>
              {facts.length > 0 && <span className="muted small">{facts.join(" · ")}</span>}
            </>
          );
          return (
            <li key={item.id}>
              {known.has(item.id) ? (
                <button type="button" className={`act-tile ${item.id === selected ? "on" : ""}`} aria-pressed={item.id === selected} onClick={() => onPick(item.id)}>
                  {body}
                </button>
              ) : (
                <div className="act-tile">{body}</div>
              )}
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

function RecordCard({ totals, matches, act, peak }: { totals: ProfileData["totals"]; matches: HistoryMatch[]; act: Act | null; peak: ActPeak | null }) {
  const wins = matches.filter((match) => match.result === "win").length;
  const losses = matches.filter((match) => match.result === "loss").length;
  const decided = wins + losses;
  const share = decided ? Math.round((100 * wins) / decided) : null;
  return (
    <section className="card centred">
      <h2 className="label">
        {act ? `Record · ${act.name}` : "Stored record"} · {plural(matches.length, "game")}
        {act ? "" : totals.matches ? ` · ${dateRange(totals.from, totals.to)}` : ""}
      </h2>
      {decided ? (
        <>
          <div className="record-big">
            <span className="green">{wins}W</span> <span className="red">{losses}L</span>
            <span className="pct"> · {share}% won</span>
          </div>
          <span className="bar split" role="img" aria-label={`${wins} wins, ${losses} losses`}>
            <span className="w" style={{ width: `${share}%` }} />
            <span className="l" style={{ width: `${100 - (share ?? 0)}%` }} />
          </span>
        </>
      ) : (
        <p className="muted small">No decided games stored yet.</p>
      )}
      {act && (
        <div className="act-peak">
          {peak ? (
            <>
              <RankIcon tier={peak.peak} className="rank-icon small" />
              <span>
                <span className="label">Peak this act</span> <b>{peak.peak.name ?? "Unknown rank"}</b>
                {typeof peak.peak.rr === "number" ? ` · ${peak.peak.rr} RR` : ""}
                {peak.peak.date && <span className="muted"> · {shortDate(peak.peak.date)}</span>}
              </span>
            </>
          ) : (
            <span className="muted small">No ranked games this act.</span>
          )}
        </div>
      )}
    </section>
  );
}

function FormStrip({ form }: { form: PlayerForm }) {
  const chips = [...form.results].reverse();
  return (
    <Card>
      <div className="strip">
        <div className="first">
          <h2 className="label">
            Last {form.sample} · {dateRange(form.from, form.to)} · oldest first
          </h2>
          <div className="form-line">
            <Chips results={chips} label={`Last ${chips.length} results, oldest first`} />
            <b>
              <span>
                {form.wins}W {form.losses}L
              </span>{" "}
              {form.rr_net !== null && (
                <span className={form.rr_net > 0 ? "green" : form.rr_net < 0 ? "red" : ""} title={form.rr_games < form.sample ? `${form.rr_games} of ${form.sample} games have RR data` : undefined}>
                  {signed(form.rr_net)} RR
                </span>
              )}
            </b>
          </div>
        </div>
        <Stat label="K/D">{form.kd ?? "–"}</Stat>
        <Stat label="Avg ACS">{num(form.acs)}</Stat>
        <Stat label="Avg ADR">{num(form.adr)}</Stat>
        <Stat label="Avg HS">{num(form.hs, "%")}</Stat>
      </div>
    </Card>
  );
}

function MatchHistory({ matches, totals, act }: { matches: HistoryMatch[]; totals: ProfileData["totals"]; act: Act | null }) {
  const [result, setResult] = useState<ResultFilter>("all");
  const [map, setMap] = useState("");
  const [agent, setAgent] = useState("");
  const [limit, setLimit] = useState(HISTORY_PAGE);

  const maps = useMemo(() => [...new Set(matches.map((match) => match.map.name))].sort(), [matches]);
  const agents = useMemo(() => [...new Set(matches.map((match) => match.agent?.name).filter((name): name is string => !!name))].sort(), [matches]);
  const shown = matches.filter(
    (match) => (result === "all" || match.result === result) && (!map || match.map.name === map) && (!agent || match.agent?.name === agent),
  );
  const filtered = result !== "all" || map || agent;
  // A page always ends with a whole day, so each day's match count stays right.
  let end = Math.min(limit, shown.length);
  const day = (index: number) => {
    const match = shown[index];
    return match ? dayKey(match.started_at) : null;
  };
  while (end > 0 && end < shown.length && day(end) === day(end - 1)) end++;
  const visible = shown.slice(0, end);
  const filter = <T,>(set: (value: T) => void) => (value: T) => {
    set(value);
    setLimit(HISTORY_PAGE);
  };

  return (
    <Card
      className="history"
      label={
        act ? (
          <>
            Match history · {act.name} · {plural(matches.length, "match", "matches")}
          </>
        ) : (
          <>
            Match history · {totals.matches ? `${plural(totals.matches, "stored match", "stored matches")} · ${dateRange(totals.from, totals.to)}` : "no stored matches"}
            {totals.matches >= totals.limit ? ` (newest ${totals.limit})` : ""}
            {totals.complete === false ? " · older games still loading" : ""}
          </>
        )
      }
      actions={
        <div className="filters" role="group" aria-label="Filter matches">
          <div className="seg" role="radiogroup" aria-label="Result">
            {(["all", "win", "loss"] as const).map((value) => (
              <button key={value} type="button" role="radio" aria-checked={result === value} className={result === value ? "on" : ""} onClick={() => filter(setResult)(value)}>
                {value === "all" ? "All" : value === "win" ? "Wins" : "Losses"}
              </button>
            ))}
          </div>
          <label className="select">
            <span className="sr-only">Map</span>
            <select value={map} onChange={(event) => filter(setMap)(event.target.value)}>
              <option value="">All maps</option>
              {maps.map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </label>
          <label className="select">
            <span className="sr-only">Agent</span>
            <select value={agent} onChange={(event) => filter(setAgent)(event.target.value)}>
              <option value="">All agents</option>
              {agents.map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </label>
        </div>
      }
    >
      {filtered && (
        <p className="muted small" role="status">
          Showing {shown.length} of {matches.length}
        </p>
      )}
      {shown.length ? (
        <>
          <div className="hist-head" aria-hidden="true">
            <span />
            <span />
            <span className="label left">Match</span>
            <span className="label">Score</span>
            <span className="label">RR</span>
            <span className="label">K/D/A</span>
            <span className="label">K/D</span>
            <span className="label">ACS</span>
            <span className="label">ADR</span>
            <span className="label">HS%</span>
          </div>
          {byDay(visible).map((group) => (
            <section key={group.key} aria-label={group.label}>
              <h3 className="date-group">
                {group.label} · {plural(group.items.length, "match", "matches")}
              </h3>
              {group.items.map((match) => (
                <HistoryRow key={match.id} match={match} />
              ))}
            </section>
          ))}
          {shown.length > visible.length && (
            <button type="button" className="link-button" onClick={() => setLimit(limit + HISTORY_PAGE)}>
              Show {Math.min(HISTORY_PAGE, shown.length - visible.length)} more · {shown.length - visible.length} left
            </button>
          )}
        </>
      ) : (
        <Empty title={matches.length ? "No matches fit these filters" : act ? `No stored matches in ${act.name}` : "No stored matches for this account"} />
      )}
    </Card>
  );
}

function HistoryRow({ match }: { match: HistoryMatch }) {
  const kind = resultKind(match.result);
  const move = match.rank_move;
  return (
    <Link to={`/matches/${match.id}`} className={`hrow ${kind}`} aria-label={`${match.map.name} on ${match.agent?.name ?? "an unknown agent"}, ${clock(match.started_at)}: open the match`}>
      <span className="stripe" aria-hidden="true" />
      <AgentIcon agent={match.agent} />
      <span className="map">
        <b>
          {match.map.name}
          {move && (
            <span className={`rankup ${move.direction}`}>
              {move.direction === "up" ? "▲" : "▼"} <span className="rk-long">{move.to?.name ?? (move.direction === "up" ? "Rank up" : "Derank")}</span>
              <span className="rk-short">{move.direction === "up" ? "Rank up" : "Derank"}</span>
            </span>
          )}
        </b>
        <span>
          {match.agent?.name ?? "Unknown agent"} · {clock(match.started_at)}
        </span>
      </span>
      <Pill result={match.result} us={match.score?.us} them={match.score?.them} />
      <span className="c xs-hide">
        <RRChange value={match.rr_change} />
      </span>
      <span className="c blue num">
        {num(match.k)}/{num(match.d)}/{num(match.a)}
      </span>
      <span className="c num xs-hide">
        <KD k={match.k} d={match.d} />
      </span>
      <span className="c num xs-hide">{num(match.acs)}</span>
      <span className="c num xs-hide">{num(match.adr)}</span>
      <span className="c num xs-hide">{num(match.hs, "%")}</span>
    </Link>
  );
}
