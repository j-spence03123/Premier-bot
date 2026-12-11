import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../api";
import { BoardHead, MatchHead, PlayerRow, Recap } from "../components/match";
import { Problem } from "../components/Problem";
import { AgentIcon, Card, Chips, Empty, Loading, Pill, playerPath, RankIcon, resultKind, RRChange, SectionTitle, Stat } from "../components/ui";
import { average, byDay, clock, dateRange, dateTime, duration, largeIcon, plural, shortDate } from "../format";
import type { MatchSummary, Overview as OverviewData, RankChange, SquadForm, SquadLine } from "../types";

const FORM_CHIPS = 10;
const RANK_CARDS = 3;
// A card grows down out of its row and folds back into it.
const ROW_HEIGHT = 66;
const OPEN_MS = 380;
const CLOSE_MS = 260;
// Rows after this many come in together rather than one after another.
const STAGGERED_ROWS = 12;

function reducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function Overview() {
  const { data, error, loading, reload } = useApi<OverviewData>("/api/overview");
  if (error && !data) return <Problem error={error} reload={reload} />;
  if (!data) return <Loading label="Loading the overview" />;

  return (
    <div className={`page ${loading ? "refreshing" : ""}`}>
      <h1 className="sr-only">Squad overview</h1>
      {data.form && <FormRow form={data.form} />}
      {data.rank_changes.length > 0 && <RankChanges changes={data.rank_changes} />}
      <SectionTitle title="Matches" />
      {data.matches.length ? (
        <MatchFeed matches={data.matches} />
      ) : (
        <Empty title="No squad matches stored yet">Matches appear here after the next sync once someone plays.</Empty>
      )}
    </div>
  );
}

function FormRow({ form }: { form: SquadForm }) {
  // Chips read left to right, oldest to newest, like the bot's history card.
  const chips = form.results.slice(0, FORM_CHIPS).reverse();
  const streak = form.streak;
  return (
    <div className="row-2">
      <Card className="centred">
        <div className="strip">
          <div className="first">
            <h2 className="label">
              Squad form · last {plural(form.sample, "match", "matches")} · {dateRange(form.from, form.to)}
            </h2>
            <div className="form-line">
              <Chips results={chips} label={`Last ${chips.length} results, oldest first`} />
              <b>
                <span className="green">{form.wins}W</span> <span className="red">{form.losses}L</span>{" "}
                {form.other > 0 && <span className="dim small-num">{form.other} other </span>}
                <span className="dim small-num">of {form.sample}</span>
              </b>
            </div>
          </div>
          <Stat label="Squad K/D">{form.kd ?? "–"}</Stat>
          <Stat label="Avg ACS">{form.avg_acs ?? "–"}</Stat>
          <Stat label="Avg ADR">{form.avg_adr ?? "–"}</Stat>
          <Stat label="Streak">
            {streak ? (
              <span className={streak.result === "win" ? "green" : "red"} title={`${plural(streak.count, streak.result === "win" ? "win" : "loss", streak.result === "win" ? "wins" : "losses")} in a row`}>
                {streak.result === "win" ? "W" : "L"}
                {streak.count}
              </span>
            ) : (
              "–"
            )}
          </Stat>
        </div>
      </Card>
      <Card className={`centred ${form.top ? "mvp" : ""}`} label={`Top performer · last ${plural(form.sample, "match", "matches")}`}>
        {form.top ? (
          <div className="top-player">
            <span className="crowned">
              <AgentIcon agent={form.top.agent} className="portrait" />
              <Crown />
            </span>
            <div>
              <Link to={playerPath(form.top.player)} className="top-name">
                {form.top.player.display_name}
              </Link>
              <div className="muted small">
                {form.top.acs} ACS over {plural(form.top.games, "game")}
              </div>
            </div>
          </div>
        ) : (
          <p className="muted small">Nobody has played 3 of these matches yet.</p>
        )}
      </Card>
    </div>
  );
}

/** The weekly recap's player-of-the-week crown: three points over a band. */
function Crown() {
  return (
    <svg className="crown" viewBox="0 0 30 22" aria-hidden="true">
      <polygon points="0,22 0,6 8.1,12.1 15,0 21.9,12.1 30,6 30,22" />
    </svg>
  );
}

function RankChanges({ changes }: { changes: RankChange[] }) {
  const [all, setAll] = useState(false);
  const shown = all ? changes : changes.slice(0, RANK_CARDS);
  return (
    <>
      <SectionTitle title="Rank changes" />
      <div className="rank-row">
        {shown.map((change) => {
          const up = change.direction === "up";
          const match = change.match;
          return (
            <Link key={`${change.player.account}-${change.match_id}`} className="rank-card" to={`/matches/${change.match_id}`}>
              <RankIcon tier={change.to ? { ...change.to, icon: largeIcon(change.to.icon) } : null} />
              <div>
                <span className={`status-chip ${up ? "up" : "down"}`}>{up ? "▲ Rank up" : "▼ Derank"}</span>
                <b className="rank-who">{change.player.display_name}</b>
                <div className="rank-what">
                  <span>{change.to?.name ?? "Unknown rank"}</span>{" "}
                  <span className="muted small">
                    · {match ? `${match.score ? `${match.score.us}–${match.score.them} ` : ""}${match.result === "win" ? "win" : match.result === "loss" ? "loss" : "game"} on ${match.map} · ` : ""}
                    {shortDate(change.date)}
                  </span>
                </div>
              </div>
            </Link>
          );
        })}
      </div>
      {changes.length > RANK_CARDS && (
        <button type="button" className="link-button" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show ${changes.length - RANK_CARDS} more`}
        </button>
      )}
    </>
  );
}

function MatchFeed({ matches }: { matches: MatchSummary[] }) {
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  // The row a card just folded back into, so it takes the keyboard focus back from the card's close button.
  const [returned, setReturned] = useState<string | null>(null);
  const rowHeights = useRef(new Map<string, number>());
  const show = (id: string, rowHeight: number) => {
    rowHeights.current.set(id, rowHeight);
    setReturned(null);
    setOpen((current) => new Set(current).add(id));
  };
  const hide = (id: string) => {
    setReturned(id);
    setOpen((current) => {
      const next = new Set(current);
      next.delete(id);
      return next;
    });
  };
  let position = 0;

  return (
    <div className="feed">
      {byDay(matches).map((group) => (
        <section key={group.key} aria-label={group.label}>
          <h3 className="date-group">
            {group.label} · {plural(group.items.length, "match", "matches")}
          </h3>
          {group.items.map((match) => {
            const order = Math.min(position++, STAGGERED_ROWS);
            return open.has(match.id) ? (
              <OpenMatch key={match.id} match={match} rowHeight={rowHeights.current.get(match.id) ?? ROW_HEIGHT} onClosed={() => hide(match.id)} />
            ) : (
              <CompactMatch key={match.id} match={match} order={order} returned={returned === match.id} onOpen={(rowHeight) => show(match.id, rowHeight)} />
            );
          })}
        </section>
      ))}
    </div>
  );
}

/** The lines on the side the match is told from: the squad's team. */
function sideLines(match: MatchSummary): SquadLine[] {
  const lead = match.squad[0]?.team;
  return match.squad.filter((line) => line.team === lead);
}

function avgRR(match: MatchSummary): number | null {
  return average(sideLines(match).map((line) => line.rr_change));
}

function CompactMatch({ match, order, returned, onOpen }: { match: MatchSummary; order: number; returned: boolean; onOpen: (rowHeight: number) => void }) {
  const row = useRef<HTMLButtonElement>(null);
  // Fixed when the row appears: a class change later would restart its entrance animation.
  const [cameBack] = useState(returned);
  useEffect(() => {
    if (cameBack) row.current?.focus({ preventScroll: true });
  }, [cameBack]);
  const kind = resultKind(match.result);
  const rr = avgRR(match);
  const names = match.squad.map((line) => line.player.display_name).join(", ");
  const time = [clock(match.started_at), duration(match.duration_ms)].filter(Boolean).join(" · ");
  return (
    <button
      ref={row}
      type="button"
      className={`mrow ${kind} ${cameBack ? "returned" : ""}`}
      style={{ "--order": order } as CSSProperties}
      onClick={(event) => onOpen(event.currentTarget.offsetHeight)}
      aria-expanded="false" aria-label={`${match.map.name}, ${dateTime(match.started_at)}: show the match card`}>
      <span className="stripe" aria-hidden="true" />
      <span className="map">
        <b>{match.map.name}</b>
        <span>{time}</span>
      </span>
      <Pill result={match.result} us={match.score?.us} them={match.score?.them} />
      <span className="who">
        <span className="stack" aria-hidden="true">
          {match.squad.slice(0, 5).map((line) => (
            <AgentIcon key={line.player.account} agent={line.agent} className="stack-icon" />
          ))}
        </span>
        <span className="who-text">
          {match.recap?.headline && <span className="headline">{match.recap.headline}</span>}
          <span className="names">{names}</span>
        </span>
      </span>
      <span className="rr">{rr === null ? <span className="dim">–</span> : <RRChange value={rr} suffix="avg RR" />}</span>
      <span className="chev" aria-hidden="true">▼</span>
    </button>
  );
}

function OpenMatch({ match, rowHeight, onClosed }: { match: MatchSummary; rowHeight: number; onClosed: () => void }) {
  const card = useRef<HTMLElement>(null);
  const [closing, setClosing] = useState(false);

  // Grow from the row's height to the card's own, before the first paint so the full card never flashes.
  useLayoutEffect(() => {
    const element = card.current;
    if (!element || typeof element.animate !== "function" || reducedMotion()) return;
    const animation = element.animate([{ height: `${rowHeight}px` }, { height: `${element.offsetHeight}px` }], {
      duration: OPEN_MS,
      easing: "cubic-bezier(0.2, 0.8, 0.2, 1)",
    });
    return () => animation.cancel();
  }, [rowHeight]);

  const close = () => {
    const element = card.current;
    if (closing) return;
    if (!element || typeof element.animate !== "function" || reducedMotion()) {
      onClosed();
      return;
    }
    setClosing(true);
    const animation = element.animate([{ height: `${element.offsetHeight}px` }, { height: `${rowHeight}px` }], {
      duration: CLOSE_MS,
      easing: "cubic-bezier(0.4, 0, 0.2, 1)",
      fill: "forwards",
    });
    animation.onfinish = onClosed;
  };

  const kind = resultKind(match.result);
  const rr = avgRR(match);
  const meta = [match.mode, duration(match.duration_ms), dateTime(match.started_at)].filter(Boolean).join(" · ");
  const side = sideLines(match);
  const others = match.squad.filter((line) => !side.includes(line));
  return (
    <article ref={card} className={`open ${kind} ${closing ? "closing" : ""}`}>
      <button type="button" className="chev collapse" onClick={close} aria-expanded="true" aria-label={`Close the ${match.map.name} card`}>
        ▲
      </button>
      <MatchHead map={match.map} meta={meta} result={match.result} score={match.score} rounds={match.rounds} level="h2" />
      {match.recap && <Recap recap={match.recap} result={match.result} squad={match.squad.map((line) => line.player)} />}
      <div className="rows">
        <BoardHead />
        <div className="board">
          {match.squad.map((line) => (
            <PlayerRow
              key={line.player.account}
              line={{ ...line, name: line.player.display_name, squad: line.player }}
              topAcs={match.top_acs}
              quiet={others.includes(line)}
            />
          ))}
        </div>
        {!match.has_detail && <p className="muted small rows-note">The full scoreboard isn't in yet, so tags, lobby places and first bloods are missing. The bot keeps trying for 30 days.</p>}
        {match.split && <p className="muted small rows-note">Squad players were on both teams; the result is for the side with more of them.</p>}
      </div>
      <div className="foot">
        <span className="label">
          {rr !== null && (
            <>
              <RRChange value={rr} /> avg RR ·{" "}
            </>
          )}
          {plural(match.squad.length, "squad member")}
        </span>
        <Link to={`/matches/${match.id}`}>{match.has_detail ? "Full scoreboard →" : "Match page →"}</Link>
      </div>
    </article>
  );
}
