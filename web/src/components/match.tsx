import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { kd, num } from "../format";
import type { Agent, MapArt, MatchRecap, PlayerRef, PsGrade, Result, Round, Score, ScoreboardPlayer, ScoreTier } from "../types";
import { AgentIcon, Bar, Img, KD, KDA, playerPath, RankIcon, resultKind, RRChange, Tags } from "./ui";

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

// ---------- Full scoreboard, with the /recent card's columns ----------

/** The stat columns that turn gold for the best value in the lobby, as on the /recent card. Deaths and first deaths
 *  are lower-is-better and never do, and neither do the two scores. */
export type BestColumn = "acs" | "k" | "a" | "pm" | "kd" | "adr" | "hs" | "fb";
export type LobbyBest = Partial<Record<BestColumn, number>>;

function columnValues(player: ScoreboardPlayer): Record<BestColumn, number | null> {
  const { k, d } = player;
  return {
    acs: player.acs,
    k,
    a: player.a,
    pm: k !== null && d !== null ? k - d : null,
    kd: k !== null && d !== null ? Math.round((k / Math.max(d, 1)) * 100) / 100 : null,
    adr: player.adr,
    hs: player.hs,
    fb: player.fb,
  };
}

/** The best value in each gold column across every player in the match. */
export function lobbyBest(players: ScoreboardPlayer[]): LobbyBest {
  const best: LobbyBest = {};
  for (const player of players) {
    for (const [column, value] of Object.entries(columnValues(player)) as [BestColumn, number | null][]) {
      if (value !== null && (best[column] === undefined || value > (best[column] ?? 0))) best[column] = value;
    }
  }
  return best;
}

// The PRS emblem's tiers, as graphics/recent_scoreboard.py draws them: a colour and which of the five bars light up.
const TIER_COLOUR: Record<ScoreTier, string> = {
  elite: "rgb(0 184 248)",
  great: "rgb(32 224 96)",
  good: "rgb(232 176 40)",
  poor: "rgb(160 192 200)",
  bad: "rgb(196 132 140)",
};
type Bar5 = "top" | "left" | "right" | "bottom left" | "bottom right";
const TIER_BARS: Record<ScoreTier, Bar5[]> = {
  elite: ["top", "left", "right", "bottom left", "bottom right"],
  great: ["left", "right", "bottom left", "bottom right"],
  good: ["top", "bottom left", "bottom right"],
  poor: ["bottom left", "bottom right"],
  bad: ["top"],
};

// The emblem's shapes in a 100×100 box: a flat-topped pentagon of five bars around a white crown.
const EMBLEM = (() => {
  const corner = (index: number, radius: number): [number, number] => {
    const angle = ((90 + 72 * index) * Math.PI) / 180;
    return [50 + radius * Math.cos(angle), 50 + radius * Math.sin(angle) * 1.02];
  };
  const along = (a: [number, number], b: [number, number], t: number) => `${(a[0] + (b[0] - a[0]) * t).toFixed(2)},${(a[1] + (b[1] - a[1]) * t).toFixed(2)}`;
  const edges: [Bar5, number, number][] = [["bottom left", 0, 1], ["left", 1, 2], ["top", 2, 3], ["right", 3, 4], ["bottom right", 4, 0]];
  const gap = 0.1;
  const bars = edges.map(([name, start, stop]) => {
    const [oa, ob, ia, ib] = [corner(start, 50), corner(stop, 50), corner(start, 34), corner(stop, 34)];
    return { name, points: [along(oa, ob, gap), along(oa, ob, 1 - gap), along(ia, ib, 1 - gap * 1.3), along(ia, ib, gap * 1.3)].join(" ") };
  });
  const core = [0, 1, 2, 3, 4].map((index) => corner(index, 34 * 0.9).map((value) => value.toFixed(2)).join(",")).join(" ");
  return { bars, core, crown: "35,58.6 35,40 43.1,49 50,36.4 56.9,49 65,40 65,58.6" };
})();

function ScoreEmblem({ tier }: { tier: ScoreTier }) {
  const lit = TIER_BARS[tier];
  return (
    <svg className="prs-emblem" viewBox="0 0 100 100" aria-hidden="true">
      {EMBLEM.bars.map((bar) => (
        <polygon key={bar.name} points={bar.points} fill={lit.includes(bar.name) ? TIER_COLOUR[tier] : "rgb(72 80 88)"} />
      ))}
      <polygon points={EMBLEM.core} fill="rgb(16 20 26)" />
      <polygon points={EMBLEM.crown} fill="rgb(240 240 244)" />
    </svg>
  );
}

const GRADE_LABEL: Record<PsGrade, string> = { pass: "Pass", merit: "Merit", distinction: "Distinction", perfect: "Perfect" };

export function ScoreHead() {
  return (
    <div className="board-head full" aria-hidden="true">
      <span />
      <span />
      <span className="label">Player</span>
      <span className="label" title="Performance score, the bot's 0–1000 rating">PRS</span>
      <span className="label c" title="Riot's Performance Score: green is Merit, purple Distinction, gold a perfect 500">PS</span>
      <span className="label">ACS</span>
      <span className="label c">K</span>
      <span className="label c">D</span>
      <span className="label c">A</span>
      <span className="label c">+/−</span>
      <span className="label c">K/D</span>
      <span className="label c">ADR</span>
      <span className="label c">HS%</span>
      <span className="label c">FB</span>
      <span className="label c">FD</span>
    </div>
  );
}

/** A full scoreboard row: the match card's portrait, name and tags, then every column of the /recent card. */
export function ScoreRow({ player, best, topAcs }: { player: ScoreboardPlayer; best: LobbyBest; topAcs: number | null }) {
  const mvp = player.tags.includes("MVP");
  const values = columnValues(player);
  const gold = (column: BestColumn) => (values[column] !== null && values[column] === best[column] ? " gold" : "");
  const cell = (column: BestColumn, text: string, tone = "") => <div className={`c num xs-hide${gold(column) || (tone ? ` ${tone}` : "")}`}>{text}</div>;
  const pm = values.pm;
  const pmText = pm === null ? "–" : pm > 0 ? `+${pm}` : String(pm);
  const pmTone = pm === null || pm === 0 ? "" : pm > 0 ? "green" : "red";
  const kdText = kd(player.k, player.d);
  const prs = player.prs;
  const ps = player.ps;
  const psText = ps ? String(ps.score) : "–";
  return (
    <div className={`prow full${mvp ? " top" : ""}${player.squad ? " squad" : " opp"}`}>
      <AgentIcon agent={player.agent} />
      <RankIcon tier={player.tier} className="rank-icon row-rank" />
      <div className="who-cell">
        <div className="name-line">
          {player.squad ? (
            <Link to={playerPath(player.squad)} className="pname">
              {player.squad.display_name}
            </Link>
          ) : (
            <span className="pname">
              {player.name}
              <span className="ptag">#{player.tag}</span>
            </span>
          )}
          <small>{player.agent?.name ?? ""}</small>
          {player.squad && player.rr_change !== null && (
            <small className="rr-inline">
              <RRChange value={player.rr_change} suffix=" RR" />
            </small>
          )}
        </div>
        <Tags tags={player.tags} />
      </div>
      <div className="prs">
        {prs ? (
          <>
            <ScoreEmblem tier={prs.tier} />
            <b className="num">{prs.score}</b>
          </>
        ) : (
          <b className="dim">–</b>
        )}
      </div>
      <div className={`c num xs-hide ps-${ps?.grade ?? "none"}`} title={ps ? GRADE_LABEL[ps.grade] : "No Performance Score"}>
        {psText}
        {ps && <span className="sr-only"> ({GRADE_LABEL[ps.grade]})</span>}
      </div>
      <div className={`acs xs-hide${gold("acs")}`}>
        <b className="num">{num(player.acs)}</b>
        <Bar value={player.acs} max={topAcs ?? 400} tone={mvp ? "gold" : "blue"} />
      </div>
      {cell("k", num(player.k))}
      <div className="c num xs-hide">{num(player.d)}</div>
      {cell("a", num(player.a))}
      {cell("pm", pmText, pmTone)}
      {cell("kd", kdText)}
      {cell("adr", num(player.adr))}
      {cell("hs", num(player.hs, "%"))}
      {cell("fb", num(player.fb))}
      <div className="c num xs-hide">{num(player.fd)}</div>
      <dl className="tap">
        {(
          [
            ["PS", psText, ps ? `ps-${ps.grade}` : ""],
            ["ACS", num(player.acs), gold("acs")],
            ["K/D/A", `${num(player.k)}/${num(player.d)}/${num(player.a)}`, ""],
            ["+/−", pmText, gold("pm") || pmTone],
            ["K/D", kdText, gold("kd")],
            ["ADR", num(player.adr), gold("adr")],
            ["HS", num(player.hs, "%"), gold("hs")],
            ["FB/FD", `${num(player.fb)}/${num(player.fd)}`, ""],
          ] as const
        ).map(([label, value, tone]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd className={tone.trim()}>{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
