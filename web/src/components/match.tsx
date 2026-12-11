import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { num } from "../format";
import type { Agent, MapArt, MatchRecap, PlayerRef, Result, Round, Score } from "../types";
import { AgentIcon, Bar, Img, KD, KDA, playerPath, resultKind, RRChange, Tags } from "./ui";

const END_LABEL: Record<NonNullable<Round["end"]>, string> = {
  e: "elimination",
  s: "spike detonated",
  d: "spike defused",
  t: "time ran out",
};

// An "@Name" in a recap; names with spaces are joined by no-break spaces, as the bot's card writes them.
const MENTION = /(@[^\s@.,!?;:'"()]+(?:\u00a0[^\s@.,!?;:'"()]+)*)/;

/** The match feed's recap: the card's headline and text, with squad members linked to their profiles. */
export function Recap({ recap, result, squad }: { recap: MatchRecap; result: Result; squad: PlayerRef[] }) {
  const byName = new Map(squad.map((player) => [player.display_name.toLocaleLowerCase(), player]));
  return (
    <div className={`recap ${resultKind(result)}`}>
      {recap.headline && <p className="recap-headline">{recap.headline}</p>}
      {recap.body && (
        <p className="recap-body">
          {recap.body.split(MENTION).map((part, index) => {
            if (index % 2 === 0) return part;
            const player = byName.get(part.slice(1).replace(/\u00a0/g, " ").toLocaleLowerCase());
            return player ? (
              <Link key={index} to={playerPath(player)} className="mention">
                {part}
              </Link>
            ) : (
              <span key={index} className="mention">
                {part}
              </span>
            );
          })}
        </p>
      )}
    </div>
  );
}

/** The match header from the bot's match card: map art, map name, the result and score, and the rounds by half. */
export function MatchHead({ map, meta, result, score, rounds, level = "h2" }: {
  map: MapArt;
  meta: string;
  result: Result;
  score: Score | null;
  rounds: Round[];
  level?: "h1" | "h2";
}) {
  const kind = resultKind(result);
  const word = kind === "w" ? "Victory" : kind === "l" ? "Defeat" : "No result";
  const Heading = level;
  return (
    <div className={`match-head ${kind}`}>
      <Img src={map.splash ?? map.list} alt="" className="art" />
      <div className="inner">
        <div className="head-top">
          <div className="head-title">
            <div className="label">{meta}</div>
            <Heading className="map-name">{map.name}</Heading>
          </div>
          <div className="outcome">
            <div className="label">
              <span aria-hidden="true">{kind === "w" ? "▲ " : kind === "l" ? "▼ " : ""}</span>
              {word}
            </div>
            <div className="score-big num" aria-label={score ? `Score ${score.us} to ${score.them}` : "Score unavailable"}>
              {score ? (
                <>
                  <span className="us">{score.us}</span>
                  <span className="dash" aria-hidden="true" />
                  <span>{score.them}</span>
                </>
              ) : (
                <span className="dim">–</span>
              )}
            </div>
          </div>
        </div>
        {rounds.length > 0 && <Halves rounds={rounds} />}
      </div>
    </div>
  );
}

function Halves({ rounds }: { rounds: Round[] }) {
  const parts = [
    { name: "1st half", rounds: rounds.filter((round) => round.n <= 12) },
    { name: "2nd half", rounds: rounds.filter((round) => round.n > 12 && round.n <= 24) },
    { name: "Overtime", rounds: rounds.filter((round) => round.n > 24) },
  ].filter((part) => part.rounds.length);
  return (
    <div className={`halves halves-${parts.length}`}>
      {parts.map((part) => {
        const won = part.rounds.filter((round) => round.squad_won === true).length;
        const lost = part.rounds.filter((round) => round.squad_won === false).length;
        const first = part.rounds[0]?.n ?? 1;
        const last = part.rounds[part.rounds.length - 1]?.n ?? first;
        return (
          <div key={part.name}>
            <div className="half-top">
              <span>{part.name}</span>
              <span>
                <span className="green">{won}</span> – <span className="red">{lost}</span>
              </span>
            </div>
            <div className="rounds" role="img" aria-label={`${part.name}: ${won} rounds won, ${lost} lost`}>
              {part.rounds.map((round) => {
                const state = round.squad_won === null ? "n" : round.squad_won ? "w" : "l";
                const verb = state === "w" ? "won" : state === "l" ? "lost" : "result unknown";
                return <i key={round.n} className={state} title={`Round ${round.n}: ${verb}${round.end ? ` · ${END_LABEL[round.end]}` : ""}`} />;
              })}
            </div>
            <div className="rounds-n" aria-hidden="true">
              <span>{first}</span>
              <span>{last}</span>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function BoardHead() {
  return (
    <div className="board-head" aria-hidden="true">
      <span />
      <span className="label">Player</span>
      <span className="label">ACS</span>
      <span className="label c">K / D / A</span>
      <span className="label c">K/D</span>
      <span className="label c">HS%</span>
      <span className="label c">FB / FD</span>
    </div>
  );
}

export interface PlayerLine {
  agent: Agent | null;
  name: string;
  /** The Riot tag, shown after the name for players outside the squad. */
  tag?: string;
  squad: PlayerRef | null;
  k: number | null;
  d: number | null;
  a: number | null;
  acs: number | null;
  hs: number | null;
  fb: number | null;
  fd: number | null;
  tags: string[];
  lobby: number | null;
  rr_change?: number | null;
}

/** One player's row, laid out like the bot's match card: portrait, name and tags, ACS bar, then the stat columns. */
export function PlayerRow({ line, topAcs, quiet = false }: { line: PlayerLine; topAcs: number | null; quiet?: boolean }) {
  const mvp = line.tags.includes("MVP");
  const name: ReactNode = line.squad ? (
    <Link to={playerPath(line.squad)} className="pname">
      {line.name}
    </Link>
  ) : (
    <span className="pname">
      {line.name}
      {line.tag && <span className="ptag">#{line.tag}</span>}
    </span>
  );
  const fbfd = line.fb === null && line.fd === null ? "–" : `${num(line.fb)} / ${num(line.fd)}`;
  return (
    <div className={`prow${mvp ? " top" : ""}${quiet ? " opp" : ""}${line.squad ? " squad" : ""}`}>
      <AgentIcon agent={line.agent} />
      <div className="who-cell">
        <div className="name-line">
          {name}
          <small>{line.agent?.name ?? ""}</small>
          {line.squad && line.rr_change !== undefined && line.rr_change !== null && (
            <small className="rr-inline">
              <RRChange value={line.rr_change} suffix=" RR" />
            </small>
          )}
        </div>
        <Tags tags={line.tags} />
      </div>
      <div className="acs xs-hide">
        <b className="num">{num(line.acs)}</b>
        <span className="rank-in">{line.lobby ? `#${line.lobby} in lobby` : ""}</span>
        <Bar value={line.acs} max={topAcs ?? 400} tone={mvp ? "gold" : "blue"} />
      </div>
      <div className="c num">
        <KDA k={line.k} d={line.d} a={line.a} />
      </div>
      <div className="c num xs-hide">
        <KD k={line.k} d={line.d} />
      </div>
      <div className="c num xs-hide">{num(line.hs, "%")}</div>
      <div className="c num xs-hide">{fbfd}</div>
      <div className="tap" aria-hidden="true">
        <span>
          ACS <b>{num(line.acs)}</b>
          {line.lobby ? ` · #${line.lobby}` : ""}
        </span>
        <span>
          K/D <b><KD k={line.k} d={line.d} /></b>
        </span>
        <span>
          HS <b>{num(line.hs, "%")}</b>
        </span>
        <span>
          FB/FD <b>{fbfd}</b>
        </span>
      </div>
    </div>
  );
}
