import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, useApi } from "../../api";
import { Segmented } from "../../components/ui";
import { IconClock, IconDefuse, IconEdit, IconExternal, IconPlay, IconShield, IconSkull, IconSpike, IconSword } from "../icons";
import { postJson, usePremier } from "../state";
import type { MatchCentre as MatchData, MatchPlayer, RoundRow } from "../types";
import { AgentIcon, InsightCard, Loaded, MapBanner, RateBar, ResultPill, TeamBadge, inZone, pct } from "../ui";

export function MatchCentre() {
  const { matchId = "" } = useParams();
  const state = useApi<MatchData>(`/api/premier/matches/${encodeURIComponent(matchId)}`);
  return <Loaded state={state}>{(data) => <MatchView data={data} reload={state.reload} />}</Loaded>;
}

const END_LABEL = { e: "Elimination", s: "Spike detonated", d: "Spike defused", t: "Time ran out" } as const;
const BUY_LABEL: { [key: string]: string } = { pistol: "Pistol", eco: "Eco", "semi-eco": "Semi-eco", "semi-buy": "Semi-buy", full: "Full buy" };

function EndIcon({ end }: { end: RoundRow["end"] }) {
  if (end === "s") return <IconSpike size={14} />;
  if (end === "d") return <IconDefuse size={14} />;
  if (end === "t") return <IconClock size={14} />;
  return <IconSkull size={14} />;
}

function MatchView({ data, reload }: { data: MatchData; reload: () => void }) {
  const [half, setHalf] = useState<"all" | "attack" | "defence">("all");
  const [round, setRound] = useState<number | null>(null);
  const minutes = data.duration_ms ? Math.round(data.duration_ms / 60000) : null;
  const regulation = data.rounds.slice(0, 24);
  const overtime = data.rounds.slice(24);
  const chosen = round !== null ? data.rounds.find((item) => item.n === round) ?? null : null;
  const ours = data.players.filter((player) => player.team === "us");
  const theirs = data.players.filter((player) => player.team === "them");
  return (
    <div className="page premier">
      <MapBanner art={data.map} tall className="hero match-hero">
        <Link to="/premier/history" className="back">Matches</Link>
        <span className="label">
          {[data.stage, data.week, data.kind === "tournament" ? "Playoffs" : "League"].filter(Boolean).join(" · ")}
        </span>
        <div className="scoreline">
          <div className="score-team">
            <TeamBadge team={data.us} size={56} />
            <b>{data.us.name}</b>
          </div>
          <div className="score-mid">
            <span className={`score-big num ${data.result === "win" ? "green" : data.result === "loss" ? "red" : ""}`}>
              {data.score.us}<span className="dim"> : </span>{data.score.them}
            </span>
            <ResultPill result={data.result} />
            {overtime.length > 0 && <span className="label">Overtime</span>}
          </div>
          <div className="score-team">
            <TeamBadge team={data.opponent} size={56} />
            <b>{data.opponent.name}</b>
          </div>
        </div>
        <p className="hero-meta">
          {data.map.name} · {inZone(data.started_at, undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })}
          {minutes ? ` · ${minutes} min` : ""}
          {typeof data.points === "number" && data.kind !== "tournament" ? ` · +${data.points} points` : ""}
        </p>
      </MapBanner>

      {data.rounds.length > 0 ? (
        <section className="card">
          <div className="card-head">
            <h2 className="label">Rounds</h2>
            <span className="dim small legend"><IconSword size={13} /> attack · <IconShield size={13} /> defence · select a round for details</span>
          </div>
          <div className="round-strip" role="list">
            {[regulation.slice(0, 12), regulation.slice(12), overtime].map((group, index) =>
              group.length ? (
                <div className={`round-half ${index === 2 ? "ot" : ""}`} key={index} role="group" aria-label={index === 0 ? "First half" : index === 1 ? "Second half" : "Overtime"}>
                  <span className="label">{index === 0 ? "1st half" : index === 1 ? "2nd half" : "OT"} · {group[0]?.side === "attack" ? "Attack" : "Defence"}</span>
                  <div className="round-cells">
                    {group.map((item) => (
                      <button
                        key={item.n}
                        type="button"
                        role="listitem"
                        className={`round-cell ${item.won ? "won" : item.won === false ? "lost" : ""} ${round === item.n ? "on" : ""}`}
                        aria-pressed={round === item.n}
                        aria-label={`Round ${item.n}: ${item.won ? "won" : "lost"} on ${item.side}${item.end ? `, ${END_LABEL[item.end]}` : ""}`}
                        onClick={() => setRound(round === item.n ? null : item.n)}
                        onMouseEnter={() => setRound(item.n)}
                      >
                        <EndIcon end={item.end} />
                        <span className="num">{item.n}</span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : null,
            )}
          </div>
          {chosen && (
            <div className="round-detail" role="status">
              <b>Round {chosen.n}</b>
              <span className={chosen.won ? "green" : "red"}>{chosen.won ? "Won" : "Lost"}</span>
              <span>{chosen.side === "attack" ? "Attacking" : "Defending"}</span>
              {chosen.end && <span>{END_LABEL[chosen.end]}{chosen.site ? ` on ${chosen.site}` : ""}</span>}
              {chosen.first_kill && <span>First kill: {chosen.first_kill === "us" ? "you" : "them"}</span>}
              {chosen.buy && <span>Buy: {BUY_LABEL[chosen.n === 1 || chosen.n === 13 ? "pistol" : chosen.buy] ?? chosen.buy} vs {BUY_LABEL[chosen.n === 1 || chosen.n === 13 ? "pistol" : chosen.their_buy ?? ""] ?? chosen.their_buy}</span>}
              {chosen.clutch && <span className="gold">{chosen.clutch.player} 1v{chosen.clutch.against} {chosen.clutch.won ? "clutch won" : "clutch lost"}</span>}
            </div>
          )}
        </section>
      ) : (
        <p className="dim small">No round-by-round data for this match.</p>
      )}

      <section className="card">
        <div className="card-head">
          <h2 className="label">Scoreboard</h2>
          <Segmented label="Rounds" value={half} onChange={setHalf} options={[{ value: "all", label: "All rounds" }, { value: "attack", label: "Attack" }, { value: "defence", label: "Defence" }]} />
        </div>
        <Scoreboard title={data.us.name} players={ours} half={half} />
        <Scoreboard title={data.opponent.name} players={theirs} half={half} />
      </section>

      <div className="pcols">
        <div className="pcol-main">
          {data.recap && (
            <section className="card recap">
              <div className="card-head"><h2 className="label">Match recap</h2><span className="dim small">From the bot's match feed</span></div>
              <p className="recap-headline">{data.recap.headline}</p>
              <p className="recap-body">{data.recap.body}</p>
            </section>
          )}
          <InsightCard insight={data.insight} title="Match summary" />
          {data.turning_points.length > 0 && (
            <section className="card">
              <div className="card-head"><h2 className="label">Turning points</h2></div>
              <ul className="bullets">{data.turning_points.map((text) => <li key={text}>{text}</li>)}</ul>
            </section>
          )}
          <Notes data={data} reload={reload} />
        </div>
        <aside className="pcol-side">
          {data.economy.length > 0 && (
            <section className="card">
              <div className="card-head"><h2 className="label">Economy</h2></div>
              <ul className="econ">
                {data.economy.map((row) => (
                  <li key={row.buy}>
                    <span>{BUY_LABEL[row.buy] ?? row.buy}</span>
                    <RateBar value={row.rate} label={`${row.buy} round win rate`} />
                    <span className="num small">{row.won}/{row.played}</span>
                  </li>
                ))}
              </ul>
              <p className="dim small">Round win rate by your buy. Pistols are rounds 1 and 13.</p>
            </section>
          )}
          <section className="card">
            <div className="card-head"><h2 className="label">Clutches</h2></div>
            {data.clutches.length ? (
              <ul className="bullets">
                {data.clutches.map((item) => item.clutch && (
                  <li key={item.n}>{item.clutch.player} won a 1v{item.clutch.against} in round {item.n}</li>
                ))}
              </ul>
            ) : (
              <p className="dim small">No clutches won.</p>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}

function Scoreboard({ title, players, half }: { title: string; players: MatchPlayer[]; half: "all" | "attack" | "defence" }) {
  const rows = players
    .map((player) => {
      const side = half === "all" ? null : player.sides[half];
      return {
        player,
        k: side ? side.k : player.k,
        d: side ? side.d : player.d,
        a: side ? side.a : player.a,
        acs: side ? side.acs : player.acs,
        adr: side ? side.adr : player.adr,
        kast: side ? side.kast : player.kast,
        fk: side ? side.fk : player.fk,
        fd: side ? side.fd : player.fd,
      };
    })
    .sort((a, b) => (b.acs ?? 0) - (a.acs ?? 0));
  return (
    <div className="table-wrap scoreboard">
      <table className="table ptable">
        <caption className="label">{title}</caption>
        <thead>
          <tr>
            <th>Player</th><th className="num">ACS</th><th className="num">K</th><th className="num">D</th><th className="num">A</th>
            <th className="num">ADR</th><th className="num">KAST</th><th className="num">FK</th><th className="num">FD</th>
            {half === "all" && <th className="num">HS%</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={`${row.player.name}#${row.player.tag}`}>
              <td>
                <span className="who">
                  <AgentIcon agent={row.player.agent} size={26} />
                  {row.player.player ? <Link to={`/premier/player/${row.player.player.member}`}>{row.player.player.display_name}</Link> : <span>{row.player.name}</span>}
                </span>
              </td>
              <td className="num"><b>{row.acs ?? "–"}</b></td>
              <td className="num">{row.k}</td>
              <td className="num">{row.d}</td>
              <td className="num">{row.a}</td>
              <td className="num">{row.adr ?? "–"}</td>
              <td className="num">{pct(row.kast)}</td>
              <td className="num">{row.fk}</td>
              <td className="num">{row.fd}</td>
              {half === "all" && <td className="num">{pct(row.player.hs)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Notes({ data, reload }: { data: MatchData; reload: () => void }) {
  const { ctx } = usePremier();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(data.notes.text);
  const [vod, setVod] = useState(data.notes.vod);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      await postJson(`/api/premier/matches/${data.id}/notes`, { text, vod, revision: data.notes.revision }, ctx.csrf);
      setEditing(false);
      reload();
    } catch (failure) {
      setError(failure instanceof ApiError && failure.status === 409 ? "Someone else changed these notes. Reload to see theirs before editing." : failure instanceof Error ? failure.message : "Couldn't save.");
    } finally {
      setSaving(false);
    }
  };
  const empty = !data.notes.text && !data.notes.vod;
  return (
    <section className="card">
      <div className="card-head">
        <h2 className="label">Team notes</h2>
        {data.can_edit && !editing && <button type="button" className="btn btn-small" onClick={() => setEditing(true)}><IconEdit size={14} /> {empty ? "Add notes" : "Edit"}</button>}
      </div>
      {editing ? (
        <div className="notes-form">
          <label className="field">Notes<textarea value={text} onChange={(event) => setText(event.target.value)} rows={4} maxLength={4000} /></label>
          <label className="field">VOD link<input value={vod} onChange={(event) => setVod(event.target.value)} placeholder="https://…" maxLength={300} /></label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <div className="notes-actions">
            <button type="button" className="btn btn-primary" disabled={saving} onClick={save}>{saving ? "Saving…" : "Save notes"}</button>
            <button type="button" className="btn" onClick={() => { setEditing(false); setText(data.notes.text); setVod(data.notes.vod); }}>Cancel</button>
          </div>
        </div>
      ) : empty ? (
        <p className="dim small">No notes for this match.</p>
      ) : (
        <>
          {data.notes.text && <p className="notes-text">{data.notes.text}</p>}
          {data.notes.vod && (
            <a href={data.notes.vod} target="_blank" rel="noopener noreferrer" className="btn btn-small vod">
              <IconPlay size={14} /> Watch the VOD <IconExternal size={13} />
            </a>
          )}
        </>
      )}
    </section>
  );
}
