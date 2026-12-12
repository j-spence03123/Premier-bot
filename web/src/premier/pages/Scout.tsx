import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useApi } from "../../api";
import { shortDate, timeAgo } from "../../format";
import { IconCheck, IconClock, IconRefresh, IconSearch, IconWarning } from "../icons";
import { postJson, usePremier } from "../state";
import type { ScoutPage, ScoutReport } from "../types";
import { AgentIcon, Form, InsightCard, Loaded, MapThumb, MatchList, Note, PageHead, RateBar, ResultPill, SideSplit, StatTile, TeamBadge, fixed, pct } from "../ui";

export function Scout() {
  const [params] = useSearchParams();
  const team = params.get("team");
  const state = useApi<ScoutPage>(`/api/premier/scout${team ? `?team=${encodeURIComponent(team)}` : ""}`);
  return <Loaded state={state}>{(data) => <ScoutView data={data} reload={state.reload} />}</Loaded>;
}

function ScoutView({ data, reload }: { data: ScoutPage; reload: () => void }) {
  const { ctx } = usePremier();
  const [params, setParams] = useSearchParams();
  const [name, setName] = useState("");
  const [tag, setTag] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const choose = (key: string | null) => {
    const next = new URLSearchParams(params);
    if (key) next.set("team", key);
    else next.delete("team");
    setParams(next);
  };

  const search = async (event: FormEvent) => {
    event.preventDefault();
    const key = `${name.trim()}#${tag.trim()}`.toLowerCase();
    if (!name.trim() || !tag.trim()) return;
    const known = data.opponents.find((team) => team.key === key);
    if (known?.scouted || known?.meetings) {
      choose(key);
      return;
    }
    if (!data.can_request) {
      setMessage({ ok: false, text: "No saved report for that team. Ask a manager to request one." });
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      const result = await postJson<{ status: string; message?: string }>("/api/premier/scout", { name: name.trim(), tag: tag.trim() }, ctx.csrf);
      setMessage({ ok: true, text: result.message || "Queued. The bot looks the team up during its next sync, within its API budget; check back in a few minutes." });
      reload();
    } catch (failure) {
      setMessage({ ok: false, text: failure instanceof Error ? failure.message : "Couldn't queue the lookup." });
    } finally {
      setBusy(false);
    }
  };

  const selected = data.selected;
  return (
    <div className="page premier">
      <PageHead kicker="Matchday" title="Opponent scouting" />
      <form className="scout-search" onSubmit={search}>
        <label className="search">
          <IconSearch size={15} />
          <input value={name} onChange={(event) => setName(event.target.value)} placeholder="Team name" aria-label="Team name" maxLength={32} />
        </label>
        <label className="search tag-input">
          <span aria-hidden="true">#</span>
          <input value={tag} onChange={(event) => setTag(event.target.value)} placeholder="Tag" aria-label="Team tag" maxLength={8} />
        </label>
        <button type="submit" className="btn btn-primary" disabled={busy || !name.trim() || !tag.trim()}>{data.can_request ? "Scout team" : "Find"}</button>
      </form>
      <p className="dim small">Lookups run in the background through the bot, one per sync, so page views never spend the team's HenrikDev quota. They reuse the same cached responses as Discord's /scout.</p>
      {message && <p className={message.ok ? "save-msg ok" : "save-msg error"} role="status">{message.ok ? <IconCheck size={15} /> : <IconWarning size={15} />} {message.text}</p>}

      <div className="pcols">
        <div className="pcol-main">
          {selected ? (
            <ScoutReportView selected={selected} canRefresh={data.can_request} onRefresh={async () => {
              const report = selected.report;
              if (!report) return;
              try {
                await postJson("/api/premier/scout", { name: report.team.name, tag: report.team.tag }, ctx.csrf);
                setMessage({ ok: true, text: "Refresh queued for the next sync." });
                reload();
              } catch (failure) {
                setMessage({ ok: false, text: failure instanceof Error ? failure.message : "Couldn't queue the refresh." });
              }
            }} />
          ) : (
            <Note>Pick a team you've played, or search for one by name and tag.</Note>
          )}
        </div>
        <aside className="pcol-side">
          <section className="card">
            <div className="card-head"><h2 className="label">Teams</h2></div>
            <ul className="opp-list">
              {data.opponents.map((team) => (
                <li key={team.key}>
                  <button type="button" className={`opp-row ${selected?.key === team.key ? "on" : ""}`} aria-current={selected?.key === team.key} onClick={() => choose(team.key)}>
                    <TeamBadge team={team} size={30} />
                    <span className="pm-what">
                      <b>{team.name}</b>
                      <span className="dim small">{team.meetings ? `${team.wins}–${team.meetings - team.wins} against you` : "Not played"}{team.scouted ? " · report" : ""}</span>
                    </span>
                  </button>
                </li>
              ))}
              {!data.opponents.length && <li className="dim small">No opponents yet.</li>}
            </ul>
          </section>
          {data.requests.length > 0 && (
            <section className="card">
              <div className="card-head"><h2 className="label">Lookups</h2></div>
              <ul className="requests">
                {data.requests.map((request, index) => (
                  <li key={index}>
                    <span className={`req ${request.status}`}>{request.status === "pending" ? <IconClock size={13} /> : request.status === "done" ? <IconCheck size={13} /> : <IconWarning size={13} />} {request.status}</span>
                    <span>{request.name}#{request.tag}</span>
                    <span className="dim small">{timeAgo(request.finished_at ?? request.requested_at)}{request.message ? ` · ${request.message}` : ""}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}

function ScoutReportView({ selected, canRefresh, onRefresh }: { selected: NonNullable<ScoutPage["selected"]>; canRefresh: boolean; onRefresh: () => void }) {
  const report: ScoutReport | null = selected.report;
  const h2h = selected.head_to_head;
  const last = h2h.matches[0];
  return (
    <>
      <section className="card scout-head">
        <TeamBadge team={report ? { name: report.team.name, tag: report.team.tag, icon: report.team.icon } : selected.team} size={64} />
        <div>
          <h2 className="scout-name">{report?.team.name ?? selected.team.name} <span className="dim">#{report?.team.tag ?? selected.team.tag}</span></h2>
          <p className="muted small">{[report?.team.division_name, report?.team.region].filter(Boolean).join(" · ") || "Division unknown"}</p>
          {report && (
            <p className="small">
              <span className="confirmed">Confirmed</span> from {report.sample} of their recent Premier matches · updated {timeAgo(report.fetched_at)}
              {report.partial && <span className="caution"> Partial: more matches load with the next lookup</span>}
            </p>
          )}
        </div>
        {canRefresh && report && <button type="button" className="btn btn-small" onClick={onRefresh}><IconRefresh size={14} /> Refresh</button>}
      </section>
      {!report && <Note>No scouting report for this team yet{canRefresh ? ": search their name and tag to queue one." : "."} Head-to-head below is from your own matches.</Note>}
      {report && (
        <>
          <div className="ptiles">
            <StatTile label="Record" value={`${report.record.wins}–${report.record.losses}`} sub={`${pct(report.record.win_rate)} in ${report.sample} matches`} />
            <StatTile label="Points" value={report.team.points ?? "–"} />
            <div className="ptile"><span className="label">Form</span><Form results={report.form} label="Their last results" /></div>
          </div>
          <InsightCard insight={selected.insight} title="Scouting summary" />
          <section className="card">
            <div className="card-head"><h2 className="label">Likely lineup</h2><span className="predicted">Predicted from recent matches</span></div>
            <ul className="scout-lineup">
              {report.likely_lineup.map((player) => (
                <li key={`${player.name}#${player.tag}`}>
                  <AgentIcon agent={player.agent} size={40} />
                  <span className="pm-what">
                    <b>{player.name}</b>
                    <span className="dim small">{player.agents.map((item) => `${item.agent} ${item.games}`).join(" · ")}</span>
                  </span>
                  <span className="num small">{player.acs ?? "–"} ACS · {fixed(player.kd)} K/D · {player.games} games</span>
                </li>
              ))}
            </ul>
          </section>
          <section className="card">
            <div className="card-head"><h2 className="label">Their maps</h2></div>
            <ul className="scout-maps">
              {report.maps.map((row) => (
                <li key={row.map}>
                  <MapThumb art={row.art} />
                  <b>{row.map}</b>
                  <span className="num small">{row.wins}–{row.losses}</span>
                  <RateBar value={row.win_rate} label={`${row.map} win rate`} />
                  <span className="num small">{pct(row.win_rate)}</span>
                </li>
              ))}
            </ul>
            <SideSplit sides={report.sides} />
          </section>
          <section className="card">
            <div className="card-head"><h2 className="label">Agent preferences</h2></div>
            <ul className="agent-freq">
              {report.agents.slice(0, 10).map((row) => (
                <li key={row.agent}>
                  <AgentIcon agent={row.art} size={28} />
                  <span>{row.agent}</span>
                  <RateBar value={row.pick_rate} label={`${row.agent} pick rate`} tone="blue" />
                  <span className="num small">{pct(row.pick_rate)}</span>
                </li>
              ))}
            </ul>
          </section>
          <section className="card">
            <div className="card-head"><h2 className="label">Their recent results</h2></div>
            <ul className="pm-list">
              {report.matches.slice(0, 8).map((match) => (
                <li key={match.match_id} className="pm-row static">
                  <MapThumb art={match.art} />
                  <span className="pm-what"><span>vs {match.opponent.name}</span><span className="dim small">{match.map} · {shortDate(match.started_at)}</span></span>
                  <ResultPill result={match.result} score={match.score} />
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
      <section className="card">
        <div className="card-head"><h2 className="label">Head to head</h2><span className="confirmed">Your matches</span></div>
        {h2h.record.matches ? (
          <>
            <p className="small">You're <b className="num">{h2h.record.wins}–{h2h.record.losses}</b> against them.{last ? <> Last meeting: <Link to={`/premier/match/${last.id}`}>{last.map.name}, {last.score.us}–{last.score.them}</Link>.</> : null}</p>
            <MatchList rows={h2h.matches} />
          </>
        ) : (
          <p className="dim small">You haven't played them in Premier.</p>
        )}
      </section>
    </>
  );
}
