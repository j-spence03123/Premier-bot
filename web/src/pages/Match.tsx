import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useApi } from "../api";
import { BoardHead, lobbyBest, MatchHead, PlayerRow, Recap, ScoreHead, ScoreRow } from "../components/match";
import { Problem } from "../components/Problem";
import { Empty, Loading, SectionTitle, Segmented } from "../components/ui";
import { dateTime, duration } from "../format";
import type { MatchDetail, Period, ScoreboardPlayer, Team } from "../types";
import type { LobbyBest } from "../components/match";

export function Match() {
  const { matchId } = useParams();
  const { data, error, reload } = useApi<MatchDetail>(`/api/matches/${encodeURIComponent(matchId ?? "")}`);
  if (error && !data) return <Problem error={error} reload={reload} />;
  if (!data) return <Loading label="Loading the match" />;

  const meta = [data.mode, duration(data.duration_ms), dateTime(data.started_at), data.region?.toUpperCase()].filter(Boolean).join(" · ");

  return (
    <div className="page">
      <MatchHead map={data.map} meta={meta} result={data.result} score={data.score} rounds={data.rounds} level="h1" />
      {data.recap && <Recap recap={data.recap} result={data.result} squad={data.squad.map((line) => line.player)} />}
      {data.split && <p className="muted small">Squad players were on both teams; the result is shown for the side with more of them.</p>}

      {data.teams.length ? (
        <TeamBoards teams={data.teams} topAcs={data.top_acs} periods={data.periods ?? []} />
      ) : (
        <div>
          <SectionTitle title="Squad in this match" />
          <Empty title="The full scoreboard isn't available yet">
            HenrikDev hasn't returned this match's details. The bot tries again during later syncs, for up to 30 days.
          </Empty>
          <BoardHead />
          <div className="board">
            {data.squad.map((line) => (
              <PlayerRow key={line.player.account} line={{ ...line, name: line.player.display_name, squad: line.player }} topAcs={data.top_acs} />
            ))}
          </div>
        </div>
      )}
      <p className="back">
        <Link to="/">← Back to the overview</Link>
      </p>
    </div>
  );
}

type View = "full" | Period;

const VIEW_LABEL: Record<View, string> = { full: "Full match", first: "1st half", second: "2nd half", overtime: "Overtime" };

/** A player's line for one period: that period's stats in place of the match's. Tags and Riot's PS cover the whole
 *  match only, so they drop out. */
function forPeriod(player: ScoreboardPlayer, period: Period): ScoreboardPlayer | null {
  const stats = player.periods?.[period];
  return stats ? { ...player, ...stats, ps: null, tags: [] } : null;
}

function TeamBoards({ teams, topAcs, periods }: { teams: Team[]; topAcs: number | null; periods: Period[] }) {
  const [view, setView] = useState<View>("full");
  const [switched, setSwitched] = useState(false);
  const shown =
    view === "full"
      ? teams
      : teams.map((team) => ({
          ...team,
          players: team.players
            .map((player) => forPeriod(player, view))
            .filter((player): player is ScoreboardPlayer => player !== null)
            .sort((a, b) => (b.acs ?? 0) - (a.acs ?? 0)),
        }));
  const players = shown.flatMap((team) => team.players);
  const best = lobbyBest(players);
  const barMax = view === "full" ? topAcs : Math.max(0, ...players.map((player) => player.acs ?? 0)) || null;
  const graded = players.some((player) => player.ps);
  const pick = (next: View) => {
    setSwitched(true);
    setView(next);
  };
  return (
    <>
      <div className="board-bar">
        {periods.length > 0 && (
          <Segmented
            label="Scoreboard period"
            value={view}
            onChange={pick}
            options={(["full", ...periods] as View[]).map((value) => ({ value, label: VIEW_LABEL[value] }))}
          />
        )}
        {/* The /recent image's key, in its words: PS grades by colour, and gold for the best in the lobby. */}
        <p className="board-legend muted small">
          {graded && (
            <>
              PS <span className="ps-merit">Merit</span> · <span className="ps-distinction">Distinction</span> · <span className="ps-perfect">500</span>
              <span className="legend-sep" aria-hidden="true">|</span>
            </>
          )}
          <span className="gold">Gold</span> = best in lobby
        </p>
      </div>
      {shown.map((team) => (
        <TeamBoard key={team.team} team={team} best={best} topAcs={barMax} view={view} switched={switched} />
      ))}
    </>
  );
}

function TeamBoard({ team, best, topAcs, view, switched }: { team: Team; best: LobbyBest; topAcs: number | null; view: View; switched: boolean }) {
  return (
    <section>
      <SectionTitle title={`${team.squad_side ? "Squad's team" : "Opponents"} · ${team.team}`} />
      <ScoreHead />
      {/* A new period fades in, rather than the numbers jumping in place. */}
      <div key={view} className={`board${switched ? " swapped" : ""}`}>
        {team.players.map((player) => (
          <ScoreRow key={`${player.name}#${player.tag}`} player={player} best={best} topAcs={topAcs} />
        ))}
      </div>
    </section>
  );
}
