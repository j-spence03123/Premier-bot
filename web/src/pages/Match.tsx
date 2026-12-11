import { Link, useParams } from "react-router-dom";
import { useApi } from "../api";
import { BoardHead, lobbyBest, MatchHead, PlayerRow, Recap, ScoreHead, ScoreRow } from "../components/match";
import { Problem } from "../components/Problem";
import { Empty, Loading, SectionTitle } from "../components/ui";
import { dateTime, duration } from "../format";
import type { MatchDetail, Team } from "../types";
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
        <TeamBoards teams={data.teams} topAcs={data.top_acs} />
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

function TeamBoards({ teams, topAcs }: { teams: Team[]; topAcs: number | null }) {
  const best = lobbyBest(teams.flatMap((team) => team.players));
  const graded = teams.some((team) => team.players.some((player) => player.ps));
  return (
    <>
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
      {teams.map((team) => (
        <TeamBoard key={team.team} team={team} best={best} topAcs={topAcs} />
      ))}
    </>
  );
}

function TeamBoard({ team, best, topAcs }: { team: Team; best: LobbyBest; topAcs: number | null }) {
  return (
    <section>
      <SectionTitle title={`${team.squad_side ? "Squad's team" : "Opponents"} · ${team.team}`} />
      <ScoreHead />
      <div className="board">
        {team.players.map((player) => (
          <ScoreRow key={`${player.name}#${player.tag}`} player={player} best={best} topAcs={topAcs} />
        ))}
      </div>
    </section>
  );
}
