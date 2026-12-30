import { type ReactNode, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AgentIcon, Card, Chips, Empty } from "../components/ui";
import { plural, timeAgo } from "../format";
import { AccaRow } from "./AccaRow";
import { BetSlip, type Pick, price } from "./BetSlip";
import type { Acca, Bet, BetPlayer, GamblingData, Market } from "./types";

/** Only one of each can land in the same game, so picking one takes the other off the slip. */
const RIVALS = [["win", "loss"], ["kills_over", "kills_under"], ["mvp", "lvp"]];

function rivals(first: string, second: string): boolean {
  return RIVALS.some((pair) => pair.includes(first) && pair.includes(second));
}

export interface Chosen {
  member: string;
  key: string;
  /** For a kills bet, the line it's at. */
  line: number | null;
  name: string;
}

/** A kills bet at another of its lines, or null when there are no odds for it there. */
function atLine(market: Market, line: number | null): Market | null {
  if (!market.lines || line === null || line === market.line) return market;
  const found = market.lines.find((item) => item.line === line);
  return found ? { ...market, ...found, label: market.label.replace(String(market.line), String(line)) } : null;
}

export function Bets({ data, chosen, onChosen, balance, reload }: { data: GamblingData; chosen: Chosen[]; onChosen: (chosen: Chosen[]) => void; balance: number; reload: () => void }) {
  const [member, setMember] = useState(data.players[0]?.member ?? "");
  const [placing, setPlacing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  // Looked up on every load, so the slip always has the latest odds.
  const find = (item: Chosen): Pick[] => {
    const who = data.players.find((other) => other.member === item.member);
    const offer = who?.markets.find((other) => other.key === item.key);
    const market = offer && atLine(offer, item.line);
    return who && market ? [{ player: who, market }] : [];
  };
  const picks = chosen.flatMap(find);
  const gone = chosen.filter((item) => !find(item).length);
  useEffect(() => {
    if (!gone.length) return;
    onChosen(chosen.filter((item) => !gone.includes(item)));
    setNotice(`Taken off your slip, as there are no odds for it now: ${gone.map((item) => item.name).join("; ")}.`);
  }, [gone.length]);

  const player = data.players.find((item) => item.member === member) ?? data.players[0];
  if (!player) return <Empty title="Nobody to bet on yet">Players appear here after they link an account with /register.</Empty>;

  const full = picks.length >= data.rules.max_picks;
  const choose = (next: Chosen[]) => {
    setNotice(null);
    onChosen(next);
  };
  const remove = (pick: Pick) => choose(chosen.filter((item) => item.member !== pick.player.member || item.key !== pick.market.key));
  const pickOf = (market: Market): Chosen => ({ member: player.member, key: market.key, line: market.line, name: `${player.display_name}, ${market.label}` });
  const toggle = (market: Market) => {
    const same = chosen.some((item) => item.member === player.member && item.key === market.key);
    if (same) return remove({ player, market });
    choose([...chosen.filter((item) => item.member !== player.member || !rivals(item.key, market.key)), pickOf(market)]);
  };
  // A kills bet that's already picked moves along with its line.
  const move = (market: Market) => choose(chosen.map((item) => (item.member === player.member && item.key === market.key ? pickOf(market) : item)));

  const tile = (item: Market) => {
    const on = chosen.some((pick) => pick.member === player.member && pick.key === item.key);
    const against = item.against && player.member === data.me.member;
    const swaps = chosen.some((pick) => pick.member === player.member && rivals(pick.key, item.key));
    const noRoom = full && !on && !swaps;
    return (
      <button key={item.key} type="button" className={`market ${on ? "on" : ""}`} aria-pressed={on} disabled={against || noRoom || placing} title={against ? "You can't bet against yourself" : noRoom ? `A bet can have up to ${data.rules.max_picks} picks` : undefined} onClick={() => toggle(item)}>
        <span>
          <b>{item.label}</b>
          <span className="dim small">{item.hits} of last {item.sample}</span>
        </span>
        <span className="odds num">{price(item.odds)}</span>
      </button>
    );
  };
  const kills = player.markets.filter((item) => item.lines);

  return (
    <>
      <div className="bet-layout">
        <Card label="Whose next game?">
          <ul className="bet-players">
            {data.players.map((item) => (
              <PlayerRow key={item.member} player={item} on={item === player} picks={picks.filter((pick) => pick.player === item).length} onPick={() => setMember(item.member)} />
            ))}
          </ul>
        </Card>
        <Card label={`${player.display_name}'s next competitive game`}>
          {player.markets.length ? (
            <>
              <div className="markets">{player.markets.filter((item) => !item.lines).map(tile)}</div>
              {kills.length > 0 && <KillsBets key={player.member} markets={kills} picked={chosen.find((item) => item.member === player.member && kills.some((market) => market.key === item.key))} busy={placing} onMove={move} tile={tile} />}
            </>
          ) : (
            <p className="muted small">No odds yet: {player.display_name} needs at least {data.rules.min_games} stored games.</p>
          )}
        </Card>
        <BetSlip picks={picks} notice={notice} busy={placing} setBusy={setPlacing} onRemove={remove} onClear={() => choose([])} balance={balance} csrf={data.csrf} reload={reload} />
      </div>
      <YourBets data={data} reload={reload} />
      <Rules rules={data.rules} />
    </>
  );
}

/** Over and under bets on kills, at whichever line the bettor sets. */
function KillsBets({ markets, picked, busy, onMove, tile }: { markets: Market[]; picked: Chosen | undefined; busy: boolean; onMove: (market: Market) => void; tile: (market: Market) => ReactNode }) {
  const [set, setSet] = useState<number | null>(null);
  // A picked bet stays within the lines it has odds for.
  const lines = markets.filter((item) => !picked || item.key === picked.key).flatMap((item) => item.lines ?? []).map((item) => item.line);
  const low = Math.min(...lines);
  const high = Math.max(...lines);
  const line = Math.min(high, Math.max(low, picked?.line ?? set ?? markets[0]?.line ?? low));
  const change = (next: number) => {
    setSet(next);
    const market = markets.find((item) => item.key === picked?.key);
    const moved = market && atLine(market, next);
    if (moved) onMove(moved);
  };
  return (
    <div className="kills-bets">
      <div className="kills-line">
        <span><b>Kills</b> <span className="dim small">Set your own line</span></span>
        <button type="button" className="line-step" aria-label="One kill fewer" disabled={busy || line <= low} onClick={() => change(line - 1)}>−</button>
        <b className="line-value num" aria-live="polite">{line}</b>
        <button type="button" className="line-step" aria-label="One kill more" disabled={busy || line >= high} onClick={() => change(line + 1)}>+</button>
        <input type="range" aria-label="Kills line" min={low} max={high} step={1} value={line} disabled={busy} onChange={(event) => change(Number(event.target.value))} />
      </div>
      <div className="markets">
        {markets.map((market) => {
          const moved = atLine(market, line);
          return moved ? tile(moved) : (
            <button key={market.key} type="button" className="market" disabled>
              <span>
                <b>{market.label.replace(String(market.line), String(line))}</b>
                <span className="dim small">No odds at this line</span>
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function PlayerRow({ player, on, picks, onPick }: { player: BetPlayer; on: boolean; picks: number; onPick: () => void }) {
  return (
    <li>
      <button type="button" className={on ? "on" : ""} aria-pressed={on} onClick={onPick}>
        <span className="bet-face">
          <AgentIcon agent={player.agent} className="bet-agent" />
          {picks > 0 && <span className="pick-count num" title={`${plural(picks, "pick")} on your slip`}>{picks}</span>}
        </span>
        <span className="bet-who">
          <b>{player.display_name}</b>
          <span className="dim small">{player.last_played ? `Played ${timeAgo(player.last_played)}` : "No games yet"}</span>
        </span>
        <Chips results={[...player.recent].reverse()} label={`Last ${player.recent.length} results, oldest first`} />
      </button>
    </li>
  );
}

function YourBets({ data, reload }: { data: GamblingData; reload: () => void }) {
  const live = (bet: Bet | Acca) => bet.status === "open" || bet.status === "cashing";
  const all = [...(data.accas ?? []).map((acca) => ({ acca, bet: null, item: acca })), ...data.bets.map((bet) => ({ acca: null, bet, item: bet }))]
    .sort((a, b) => Number(live(b.item)) - Number(live(a.item)) || b.item.placed_at.localeCompare(a.item.placed_at));
  return (
    <Card label="Your bets">
      {all.length ? (
        <ul className="bet-list">
          {all.map(({ acca, bet }) => (acca ? <AccaRow key={`acca-${acca.id}`} acca={acca} csrf={data.csrf} reload={reload} /> : <BetRow key={`bet-${bet.id}`} bet={bet} />))}
        </ul>
      ) : (
        <p className="muted small">You haven't placed any bets yet.</p>
      )}
    </Card>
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

function Rules({ rules }: { rules: GamblingData["rules"] }) {
  return (
    <Card label="How bets work">
      <ul className="rules-list muted small">
        <li><b>The game:</b> a bet is on the first competitive game a player starts after you place it, on any linked account. MVP and LVP are for their own team.</li>
        <li><b>Kills:</b> set your own line for over or under, and the odds change with it. They come from how many kills the player usually gets.</li>
        <li><b>Accas:</b> pick up to {rules.max_picks} bets and the odds multiply, up to {price(rules.max_acca_odds)}. Every pick has to land. Picks on the same player pay less than multiplied, as one often brings the other.</li>
        <li><b>Same game:</b> players in one game tend to do well or badly together, so an acca pays 30% less for each extra player who shares one. A win or loss they share counts once, at the longest of their odds. It never pays less than the longest of them alone, and the slip shows what it pays if they all share a game.</li>
        <li><b>Refunds:</b> a bet is refunded after a draw, if there's no scoreboard to settle it, or if they don't play for {rules.refund_days} days. In an acca, that pick is taken out and the rest stand.</li>
        <li><b>Cash out:</b> once a pick has landed you can take 90% of what the landed picks have made, or less if the rest now look less likely. The price locks when you click, and it's paid about an hour later: if a pick's game had already started, that game counts instead.</li>
        <li><b>Losing:</b> your stake goes to the player you bet on, or whoever's pick lost the acca, unless that's you. The bot tells players in Discord when you bet on them. Odds come from their last {rules.sample_games} games.</li>
      </ul>
    </Card>
  );
}
