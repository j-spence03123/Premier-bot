import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, useApi } from "../api";
import { Problem } from "../components/Problem";
import { AgentIcon, Card, Chips, Empty, Loading, Segmented } from "../components/ui";
import { plural, timeAgo } from "../format";
import { postJson } from "../premier/state";
import { Blackjack, type Table } from "./Blackjack";
import { RollingNumber } from "./effects";
import "./gambling.css";
import { StakeInput, validStake } from "./StakeInput";
import type { Bet, BetPlayer, GamblingData, Market, Standing } from "./types";

type Tab = "bets" | "blackjack" | "leaderboard";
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
      {tab === "bets" && <Bets data={data} balance={balance} reload={reload} />}
      {tab === "blackjack" && <Blackjack table={table ?? { hand: data.hand, streak: 0 }} onTable={setTable} csrf={data.csrf} balance={balance} onCredits={setCredits} reload={reload} />}
      {tab === "leaderboard" && <Leaderboard rows={data.leaderboard} />}
    </div>
  );
}

function price(odds: number): string {
  return (odds / 100).toFixed(2);
}

function Bets({ data, balance, reload }: { data: GamblingData; balance: number; reload: () => void }) {
  const [member, setMember] = useState(data.players[0]?.member ?? "");
  const [key, setKey] = useState<string | null>(null);
  const player = data.players.find((item) => item.member === member) ?? data.players[0];
  const market = player?.markets.find((item) => item.key === key) ?? null;
  if (!player) return <Empty title="Nobody to bet on yet">Players appear here after they link an account with /register.</Empty>;

  return (
    <>
      <div className="bet-layout">
        <Card label="Whose next game?">
          <ul className="bet-players">
            {data.players.map((item) => (
              <li key={item.member}>
                <button type="button" className={item === player ? "on" : ""} aria-pressed={item === player} onClick={() => { setMember(item.member); setKey(null); }}>
                  <AgentIcon agent={item.agent} className="bet-agent" />
                  <span className="bet-who">
                    <b>{item.display_name}</b>
                    <span className="dim small">{item.last_played ? `Played ${timeAgo(item.last_played)}` : "No games yet"}</span>
                  </span>
                  <Chips results={[...item.recent].reverse()} label={`Last ${item.recent.length} results, oldest first`} />
                </button>
              </li>
            ))}
          </ul>
        </Card>
        <Card label={`${player.display_name}'s next competitive game`}>
          {player.markets.length ? (
            <div className="markets">
              {player.markets.map((item) => {
                const blocked = item.against && player.member === data.me.member;
                return (
                  <button key={item.key} type="button" className={`market ${item.key === key ? "on" : ""}`} aria-pressed={item.key === key} disabled={blocked} title={blocked ? "You can't bet against yourself" : undefined} onClick={() => setKey(item.key)}>
                    <span>
                      <b>{item.label}</b>
                      <span className="dim small">{item.hits} of last {item.sample}</span>
                    </span>
                    <span className="odds num">{price(item.odds)}</span>
                  </button>
                );
              })}
            </div>
          ) : (
            <p className="muted small">No odds yet: {player.display_name} needs at least {data.rules.min_games} stored games.</p>
          )}
          <Slip key={`${player.member}-${key}`} player={player} market={market} balance={balance} csrf={data.csrf} reload={reload} />
          <p className="dim small bet-rules">
            A bet is on the first competitive game they start after you place it, on any linked account. MVP and LVP are for their own team. Odds come from their last {data.rules.sample_games} games. If you lose, your stake goes to the player you bet on, unless that's you. The bot tells them in Discord when you bet. Bets are final, and refunded after a draw, if there's no scoreboard to settle them, or if they don't play for {data.rules.refund_days} days.
          </p>
        </Card>
      </div>
      <Card label="Your bets">
        {data.bets.length ? (
          <ul className="bet-list">
            {data.bets.map((bet) => <BetRow key={bet.id} bet={bet} />)}
          </ul>
        ) : (
          <p className="muted small">You haven't placed any bets yet.</p>
        )}
      </Card>
    </>
  );
}

function Slip({ player, market, balance, csrf, reload }: { player: BetPlayer; market: Market | null; balance: number; csrf: string; reload: () => void }) {
  const [stake, setStake] = useState("10");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; bad: boolean } | null>(null);
  const amount = validStake(stake, balance);
  if (!market) return <p className="slip muted">Pick a bet above.</p>;

  const place = async () => {
    if (amount === null) return;
    setBusy(true);
    setMessage(null);
    try {
      await postJson("/api/gambling/bets", { player: player.member, market: market.key, line: market.line, odds: market.odds, stake: amount }, csrf);
      setMessage({ text: `Bet placed: ${amount} on ${player.display_name}, ${market.label}.`, bad: false });
      reload();
    } catch (failure) {
      setMessage({ text: failure instanceof Error ? failure.message : "Couldn't place the bet.", bad: true });
      if (failure instanceof ApiError && failure.status === 409) reload();
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="slip" onSubmit={(event) => { event.preventDefault(); void place(); }}>
      <StakeInput value={stake} onChange={setStake} balance={balance} disabled={busy} />
      <span className="slip-return">
        <span className="label">Returns</span>
        <b className="num">{amount === null ? "–" : Math.floor((amount * market.odds) / 100).toLocaleString()}</b>
      </span>
      <button type="submit" className="btn btn-gold" disabled={busy || amount === null}>Place bet</button>
      {message && <span className={`slip-message small ${message.bad ? "red" : "green"}`} role={message.bad ? "alert" : "status"}>{message.text}</span>}
    </form>
  );
}

const STATUS = { open: "Open", won: "Won", lost: "Lost", void: "Refunded" } as const;

function BetRow({ bet }: { bet: Bet }) {
  return (
    <li>
      <span className="bet-what">
        <b>{bet.player.display_name}: {bet.label}</b>
        <span className="dim small">
          {bet.stake} at {price(bet.odds)} · {timeAgo(bet.placed_at)}
          {bet.match_id && <> · <Link className="blue" to={`/matches/${bet.match_id}`}>Match</Link></>}
        </span>
      </span>
      <span className={`bet-status is-${bet.status}`}>
        {STATUS[bet.status]}
        {bet.payout > 0 && <b className="num"> +{bet.payout.toLocaleString()}</b>}
      </span>
    </li>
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
