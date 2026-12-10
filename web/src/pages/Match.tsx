import { Fragment, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useApi } from "../api";
import { Problem } from "../components/Problem";
import { AgentIcon, Empty, Img, KDA, Loading, Panel, PlayerLink, RankBadge, ResultTag, RRChange } from "../components/ui";
import { dateTime, duration, num } from "../format";
import type { MatchDetail, Round, Team } from "../types";

const END_LABEL: Record<NonNullable<Round["end"]>, string> = {
  e: "Elimination",
  s: "Spike detonated",
  d: "Spike defused",
  t: "Time ran out",
};

export function Match() {
  const { matchId } = useParams();
  const { data, error, reload } = useApi<MatchDetail>(`/api/matches/${encodeURIComponent(matchId ?? "")}`);
  if (error && !data) return <Problem error={error} reload={reload} />;
  if (!data) return <Loading label="Loading the match" />;

  const meta = [data.mode, dateTime(data.started_at), duration(data.duration_ms), data.region?.toUpperCase()].filter(Boolean);

  return (
    <div className="page">
      <header className={`match-hero outcome-${data.result ?? "none"}`}>
        <Img src={data.map.splash ?? data.map.list} alt="" className="match-hero-art" />
        <div className="match-hero-body">
          <p className="eyebrow">{meta.join(" · ")}</p>
          <h1>{data.map.name}</h1>
          <div className="match-hero-score">
            <ResultTag result={data.result} long />
            <span className="big-score" aria-label={data.score ? `Score ${data.score.us} to ${data.score.them}` : "Score unavailable"}>
              {data.score ? (
                <>
                  <span>{data.score.us}</span>
                  <span className="dash" aria-hidden="true">–</span>
                  <span>{data.score.them}</span>
                </>
              ) : (
                "–"
              )}
            </span>
          </div>
          {data.split && <p className="small">Registered players were on both teams; the result is shown for the side with more of them.</p>}
        </div>
      </header>

      {data.rounds.length ? <RoundStrip rounds={data.rounds} /> : null}

      {data.teams.length ? (
        data.teams.map((team) => <Scoreboard key={team.team} team={team} />)
      ) : (
        <>
          <Panel title="Squad in this match">
            <Empty title="The full scoreboard isn't available">
              HenrikDev hasn't returned this match's details. The bot tries again during later syncs, for up to 30 days.
            </Empty>
            <ul className="feed-squad">
              {data.squad.map((line) => (
                <li key={line.player.account} className="feed-line">
                  <AgentIcon agent={line.agent} size={28} />
                  <PlayerLink player={line.player} showRiotId />
                  <KDA k={line.k} d={line.d} a={line.a} />
                  <span className="feed-acs"><span className="num-strong">{num(line.acs)}</span> <span className="muted">ACS</span></span>
                  <RRChange value={line.rr_change} />
                </li>
              ))}
            </ul>
          </Panel>
        </>
      )}
      <p className="back"><Link to="/">← Back to the overview</Link></p>
    </div>
  );
}

function RoundStrip({ rounds }: { rounds: Round[] }) {
  const won = rounds.filter((round) => round.squad_won).length;
  return (
    <Panel title="Rounds" note={`${won} won, ${rounds.length - won} lost · first half 1–12, overtime after 24`}>
      <ol className="rounds" aria-label="Round results">
        {rounds.map((round) => {
          const kind = round.squad_won === null ? "none" : round.squad_won ? "win" : "loss";
          const end = round.end ? END_LABEL[round.end] : "How it ended is unknown";
          return (
            <li
              key={round.n}
              className={`round round-${kind} ${round.n === 13 || round.n === 25 ? "round-break" : ""}`}
              title={`Round ${round.n}: ${kind === "win" ? "won" : kind === "loss" ? "lost" : "unknown"} · ${end}`}
            >
              <span className="round-n">{round.n}</span>
              <span className="round-mark" aria-hidden="true">{kind === "win" ? "W" : kind === "loss" ? "L" : "?"}</span>
              <span className="round-end" aria-hidden="true">{round.end ? round.end.toUpperCase() : ""}</span>
              <span className="sr-only">Round {round.n} {kind === "win" ? "won" : kind === "loss" ? "lost" : ""}, {end}</span>
            </li>
          );
        })}
      </ol>
      <p className="legend small muted">
        W won · L lost · E elimination · S spike detonated · D spike defused · T time ran out
      </p>
    </Panel>
  );
}

function Scoreboard({ team }: { team: Team }) {
  const [open, setOpen] = useState<number | null>(null);
  const title = team.squad_side ? "Squad's team" : "Opponents";
  const verdict = team.won === null ? "" : team.won ? "Won" : "Lost";
  return (
    <Panel
      title={
        <>
          {title} <span className="muted">· {team.team}</span>
        </>
      }
      note={`${verdict}${team.rounds_won !== null ? ` ${team.rounds_won}–${team.rounds_lost}` : ""}`}
      className={team.squad_side ? "scoreboard squad-side" : "scoreboard"}
    >
      <div className="table-wrap">
        <table className="table board">
          <thead>
            <tr>
              <th scope="col">Player</th>
              <th scope="col" className="extra">Rank</th>
              <th scope="col" className="num">K / D / A</th>
              <th scope="col" className="num">ACS</th>
              <th scope="col" className="num extra">ADR</th>
              <th scope="col" className="num extra">HS%</th>
              <th scope="col" className="num extra">FB</th>
              <th scope="col" className="num extra">FD</th>
              <th scope="col" className="num extra">RR</th>
              <th scope="col" className="toggle-col"><span className="sr-only">More</span></th>
            </tr>
          </thead>
          <tbody>
            {team.players.map((player, index) => (
              <Fragment key={`${player.name}#${player.tag}`}>
                <tr className={player.squad ? "squad-row" : ""}>
                  <th scope="row">
                    <span className="board-player">
                      <AgentIcon agent={player.agent} size={30} />
                      <span>
                        {player.squad ? (
                          <PlayerLink player={player.squad} showRiotId />
                        ) : (
                          <span className="player-name plain">
                            {player.name}
                            <span className="muted">#{player.tag}</span>
                          </span>
                        )}
                        {player.squad && <span className="chip chip-squad">Squad</span>}
                      </span>
                    </span>
                  </th>
                  <td className="extra"><RankBadge tier={player.tier} size="sm" unavailable="–" /></td>
                  <td className="num"><KDA k={player.k} d={player.d} a={player.a} /></td>
                  <td className="num num-strong">{num(player.acs)}</td>
                  <td className="num extra">{num(player.adr)}</td>
                  <td className="num extra">{num(player.hs, "%")}</td>
                  <td className="num extra">{num(player.fb)}</td>
                  <td className="num extra">{num(player.fd)}</td>
                  <td className="num extra">{player.squad ? <RRChange value={player.rr_change} /> : ""}</td>
                  <td className="toggle-col">
                    <button type="button" className="row-toggle" aria-expanded={open === index} aria-label={`More stats for ${player.name}`} onClick={() => setOpen(open === index ? null : index)}>
                      {open === index ? "−" : "+"}
                    </button>
                  </td>
                </tr>
                {open === index && (
                  <tr className="row-detail">
                    <td colSpan={10}>
                      <dl className="facts facts-inline">
                        <div><dt>Rank</dt><dd><RankBadge tier={player.tier} size="sm" unavailable="–" /></dd></div>
                        <div><dt>ADR</dt><dd>{num(player.adr)}</dd></div>
                        <div><dt>HS%</dt><dd>{num(player.hs, "%")}</dd></div>
                        <div><dt>First bloods</dt><dd>{num(player.fb)}</dd></div>
                        <div><dt>First deaths</dt><dd>{num(player.fd)}</dd></div>
                        {player.squad && <div><dt>RR</dt><dd><RRChange value={player.rr_change} /></dd></div>}
                      </dl>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
