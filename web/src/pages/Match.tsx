import { Link, useParams } from "react-router-dom";
import { useApi } from "../api";
import { BoardHead, MatchHead, PlayerRow, Recap } from "../components/match";
import { Problem } from "../components/Problem";
import { Empty, Loading, SectionTitle } from "../components/ui";
import { dateTime, duration } from "../format";
import type { MatchDetail, Team } from "../types";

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
        data.teams.map((team) => <TeamBoard key={team.team} team={team} topAcs={data.top_acs} />)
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

function TeamBoard({ team, topAcs }: { team: Team; topAcs: number | null }) {
  const verdict = team.won === null ? "" : team.won ? "won" : "lost";
  const score = team.rounds_won !== null && team.rounds_lost !== null ? ` ${team.rounds_won}–${team.rounds_lost}` : "";
  const squadCount = team.players.filter((player) => player.squad).length;
  return (
    <section>
      <SectionTitle
        title={`${team.squad_side ? "Squad's team" : "Opponents"} · ${team.team}`}
        tone={team.won === null ? undefined : team.won ? "green" : "red"}
        note={`${verdict}${score}${squadCount ? " · squad names link to their profiles" : ""}`}
      />
      <BoardHead />
      <div className="board">
        {team.players.map((player) => (
          <PlayerRow
            key={`${player.name}#${player.tag}`}
            line={{ ...player, name: player.squad ? player.squad.display_name : player.name, tag: player.squad ? undefined : player.tag }}
            topAcs={topAcs}
            quiet={!player.squad}
          />
        ))}
      </div>
    </section>
  );
}
