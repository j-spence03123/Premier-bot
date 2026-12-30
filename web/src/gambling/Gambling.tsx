import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useApi } from "../api";
import { Problem } from "../components/Problem";
import { Card, Loading, Segmented } from "../components/ui";
import { plural } from "../format";
import { Bets, type Chosen } from "./Bets";
import { Blackjack, type Table } from "./Blackjack";
import { RollingNumber } from "./effects";
import "./gambling.css";
import type { GamblingData, Standing } from "./types";

type Tab = "bets" | "blackjack" | "leaderboard";
/** How often open bets are checked for results while the page is on screen. */
const REFRESH_MS = 60_000;
const TABS: { value: Tab; label: string }[] = [
  { value: "bets", label: "Bets" },
  { value: "blackjack", label: "Blackjack" },
  { value: "leaderboard", label: "Leaderboard" },
];

/** /casino: bets on players' next games, blackjack and who has the most credits. All play money. */
export function Gambling() {
  const { data, error, reload } = useApi<GamblingData>("/api/gambling");
  const [params, setParams] = useSearchParams();
  const tab = TABS.find((item) => item.value === params.get("tab"))?.value ?? "bets";
  // The balance after the last bet or hand, until the page's own data catches up.
  const [credits, setCredits] = useState<number | null>(null);
  useEffect(() => setCredits(null), [data]);
  const [table, setTable] = useState<Table | null>(null);
  const [chosen, setChosen] = useState<Chosen[]>([]);
  const waiting = !!data && [...data.bets, ...(data.accas ?? [])].some((bet) => bet.status === "open" || bet.status === "cashing");
  useEffect(() => {
    if (tab !== "bets") return;
    const refresh = () => {
      if (document.visibilityState === "visible") reload();
    };
    const timer = waiting ? setInterval(refresh, REFRESH_MS) : undefined;
    document.addEventListener("visibilitychange", refresh);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [tab, waiting, reload]);

  if (error && !data) return <Problem error={error} reload={reload} />;
  if (!data) return <Loading label="Loading the casino" />;
  const balance = credits ?? data.me.credits;

  return (
    <div className="page gambling">
      <div className="page-title">
        <div>
          <div className="label">Play money only</div>
          <h1>The Casino</h1>
        </div>
        <div className="balance" role="status">
          <span className="label">Your credits</span>
          <RollingNumber value={balance} />
        </div>
      </div>
      <p className="muted small">
        Everyone starts with {data.rules.starting_credits} credits and earns {data.rules.win_reward} for each competitive game they win.
      </p>
      <Segmented
        label="Casino sections"
        value={tab}
        onChange={(value) => setParams(value === "bets" ? {} : { tab: value }, { replace: true })}
        options={TABS}
      />
      {tab === "bets" && <Bets data={data} chosen={chosen} onChosen={setChosen} balance={balance} reload={reload} />}
      {tab === "blackjack" && <Blackjack table={table ?? { hand: data.hand, streak: 0 }} onTable={setTable} csrf={data.csrf} balance={balance} onCredits={setCredits} reload={reload} />}
      {tab === "leaderboard" && <Leaderboard rows={data.leaderboard} />}
    </div>
  );
}

function Leaderboard({ rows }: { rows: Standing[] }) {
  return (
    <Card label="Most credits">
      <div className="board-scroll">
        <table className="table credits-table">
          <thead>
            <tr>
              <th className="num">#</th>
              <th>Player</th>
              <th className="num">Credits</th>
              <th className="num">In play</th>
              <th className="num">Bets</th>
              <th className="num">Bets W–L</th>
              <th className="num">Blackjack W–L</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={row.member ?? `guest-${index}`} className={row.you ? "you" : ""}>
                <td className="num">{row.place}</td>
                <td>
                  {row.member ? <Link to={`/players/${row.member}`}><b>{row.display_name}</b></Link> : <b>{row.display_name}</b>}
                  {row.you && <span className="dim"> (you)</span>}
                </td>
                <td className="num gold"><b>{row.credits.toLocaleString()}</b></td>
                <td className="num">{row.in_play.toLocaleString()}</td>
                <td className="num" title={row.bets_open ? plural(row.bets_open, "open bet") : undefined}>{row.bets}</td>
                <td className="num"><Record won={row.bets_won} lost={row.bets_lost} /></td>
                <td className="num"><Record won={row.hands_won} lost={row.hands_lost} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function Record({ won, lost }: { won: number; lost: number }) {
  if (!won && !lost) return <span className="dim">–</span>;
  return <><span className="green">{won}W</span> <span className="red">{lost}L</span></>;
}
