import { useEffect, useRef, useState } from "react";
import { getJson } from "../api";
import { Card } from "../components/ui";
import { postJson } from "../premier/state";
import { calmMotion, Confetti, playSound, readySound, useSound } from "./effects";
import { StakeInput, validStake } from "./StakeInput";
import type { GamblingData, Hand } from "./types";

const SUITS: Record<string, { mark: string; name: string }> = {
  S: { mark: "♠", name: "spades" },
  H: { mark: "♥", name: "hearts" },
  D: { mark: "♦", name: "diamonds" },
  C: { mark: "♣", name: "clubs" },
};

/** What's on the table so far. The server answers at once; the cards then come out one at a time. */
interface Frame {
  player: number;
  dealer: number;
  /** How many of the dealer's cards are face up. */
  faceUp: number;
  /** The result is showing. */
  settled: boolean;
}

/** The hand on the table and the run of wins, kept by the page so they survive a change of tab. */
export interface Table {
  hand: Hand | null;
  streak: number;
}

const EMPTY: Frame = { player: 0, dealer: 0, faceUp: 0, settled: false };

function finalFrame(hand: Hand): Frame {
  return { player: hand.player.length, dealer: Math.max(2, hand.dealer.length), faceUp: hand.dealer.length, settled: hand.result !== null };
}

/** Every step from what's showing to the hand as it now stands. */
function steps(from: Frame, hand: Hand): Frame[] {
  const list: Frame[] = [];
  let now = from;
  const add = (change: Partial<Frame>) => list.push((now = { ...now, ...change }));
  if (from.player === 0) {
    add({ player: 1 });
    add({ dealer: 1, faceUp: 1 });
    add({ player: 2 });
    add({ dealer: 2 });
  }
  while (now.player < hand.player.length) add({ player: now.player + 1 });
  if (hand.result) {
    while (now.faceUp < hand.dealer.length) add({ faceUp: now.faceUp + 1, dealer: Math.max(now.dealer, now.faceUp + 1) });
    add({ settled: true });
  }
  return list;
}

/** How long to wait before a step: the dealer's own cards are worth a little suspense. */
function pause(from: Frame, to: Frame): number {
  if (to.settled) return 550;
  return to.faceUp > from.faceUp && from.dealer >= 2 ? 750 : 260;
}

function total(cards: string[]): number {
  const ranks = cards.map((card) => card.slice(0, -1));
  const hard = ranks.reduce((sum, rank) => sum + (rank === "A" ? 1 : Number(rank) || 10), 0);
  return ranks.includes("A") && hard <= 11 ? hard + 10 : hard;
}

function outcome(hand: Hand): { title: string; detail: string; tone: string } {
  const profit = `+${(hand.payout - hand.stake).toLocaleString()}`;
  if (hand.result === "blackjack") return { title: "Blackjack!", detail: profit, tone: "jackpot" };
  if (hand.result === "win") return { title: hand.dealer_total > 21 ? "Dealer busts!" : "You win!", detail: profit, tone: "won" };
  if (hand.result === "push") return { title: "Push", detail: "Your stake is returned", tone: "push" };
  return { title: hand.player_total > 21 ? "Bust" : "Dealer wins", detail: `−${hand.stake.toLocaleString()}`, tone: "lost" };
}

interface Reply {
  hand: Hand;
  credits: number;
}

interface Props {
  table: Table;
  onTable: (table: Table) => void;
  csrf: string;
  balance: number;
  onCredits: (credits: number) => void;
  reload: () => void;
}

export function Blackjack({ table, onTable, csrf, balance, onCredits, reload }: Props) {
  const { hand, streak } = table;
  const [frame, setFrame] = useState<Frame>(() => (hand ? finalFrame(hand) : EMPTY));
  const [queue, setQueue] = useState<Frame[]>([]);
  const [stake, setStake] = useState("10");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Set when a hand ends while it's on screen, so coming back to an old win doesn't celebrate it again.
  const [celebrate, setCelebrate] = useState(false);
  const [sound, toggleSound] = useSound();
  const here = useRef(true);
  const played = useRef(false);

  // The other tabs only need to catch up once the viewer leaves this one.
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
      if (played.current) reload();
    };
  }, [reload]);

  // Bring the next card out, and pay up after the last one.
  const pending = useRef<Reply | null>(null);
  useEffect(() => {
    const next = queue[0];
    if (!next) return;
    const timer = window.setTimeout(() => {
      setFrame(next);
      setQueue(queue.slice(1));
      const reply = pending.current;
      if (!next.settled) playSound("card");
      else if (reply?.hand.result) {
        pending.current = null;
        const { result } = reply.hand;
        playSound(result);
        setCelebrate(true);
        onCredits(reply.credits);
        onTable({ hand: reply.hand, streak: result === "loss" ? 0 : result === "push" ? streak : streak + 1 });
      }
    }, calmMotion() ? 0 : pause(frame, next));
    return () => window.clearTimeout(timer);
  }, [queue, frame, streak, onCredits, onTable]);

  const over = hand !== null && hand.result !== null && frame.settled;
  const playing = hand !== null && !over;
  const waiting = busy || queue.length > 0;
  const amount = validStake(stake, balance);

  const send = async (path: string, body: unknown, from: Frame, staked: number) => {
    readySound();
    setBusy(true);
    setError(null);
    // A new deal clears the last result straight away, so it can't be mistaken for this hand's.
    if (from === EMPTY) onTable({ hand: null, streak });
    try {
      const reply = await postJson<Reply>(path, body, csrf);
      played.current = true;
      onTable({ hand: reply.hand, streak });
      if (!here.current) {
        reload();
        return;
      }
      // The new balance would give the result away, so until the cards are out only the stake comes off.
      onCredits(balance - staked);
      pending.current = reply;
      setCelebrate(false);
      setFrame(from);
      setQueue(steps(from, reply.hand));
    } catch (failure) {
      const reason = failure instanceof Error ? failure.message : "Something went wrong.";
      setError((await catchUp(from === EMPTY)) ?? reason);
    } finally {
      setBusy(false);
    }
  };
  /** After a failed request the server may still have dealt or played the hand, so show how things really stand.
   *  Returns what to tell the viewer, or null when nothing had changed. */
  const catchUp = async (dealing: boolean): Promise<string | null> => {
    let now: GamblingData;
    try {
      now = await getJson<GamblingData>("/api/gambling");
    } catch {
      return "Couldn't reach the casino. Try again in a moment.";
    }
    played.current = true;
    onCredits(now.me.credits);
    onTable({ hand: now.hand, streak });
    setCelebrate(false);
    setFrame(now.hand ? finalFrame(now.hand) : EMPTY);
    if (now.hand) return dealing ? "This hand is still in play, so finish it first." : "The connection dropped, so check your cards and try again.";
    return dealing ? null : "The connection dropped, but that hand is finished and your credits are up to date.";
  };
  const act = (action: "hit" | "stand" | "double") => {
    if (hand) void send(`/api/gambling/blackjack/${hand.id}`, { action, cards: hand.player.length }, frame, action === "double" ? hand.stake : 0);
  };

  const end = over ? outcome(hand) : null;
  const won = end?.tone === "won" || end?.tone === "jackpot";
  const mine = hand?.player.slice(0, frame.player) ?? [];
  const theirs = hand?.dealer.slice(0, frame.faceUp) ?? [];
  const dealersTurn = playing && hand.result !== null && frame.player === hand.player.length;

  return (
    <Card label="Blackjack" className="blackjack">
      <div className={`felt ${end && celebrate ? end.tone : ""}`}>
        <button type="button" className="sound" aria-pressed={sound} onClick={toggleSound}>Sound {sound ? "on" : "off"}</button>
        {streak > 1 && <span key={streak} className="streak">{streak} wins in a row</span>}
        <Row title="Dealer" id={hand?.id} cards={theirs} slots={frame.dealer} winner={over && hand.result === "loss"} />
        <div className="felt-middle">
          {hand && <span key={`chip-${hand.id}`} className={`bet-chip ${end?.tone ?? ""}`} aria-hidden="true">{hand.stake.toLocaleString()}</span>}
          <div role="status">
            {end ? (
              <div className={`verdict ${end.tone}`}><b>{end.title}</b><span className="num">{end.detail}</span></div>
            ) : (
              <span className="muted">{dealersTurn ? "Dealer's turn…" : playing ? `${hand.stake.toLocaleString()} credits on this hand` : "Place a stake to be dealt in"}</span>
            )}
          </div>
        </div>
        <Row title="You" id={hand?.id} cards={mine} slots={frame.player} winner={won} />
        {won && celebrate && <Confetti key={hand?.id} pieces={end?.tone === "jackpot" ? 110 : 45} />}
      </div>
      {playing ? (
        <div className="hand-actions">
          <button type="button" className="btn btn-gold" disabled={waiting} onClick={() => act("hit")}>Hit</button>
          <button type="button" className="btn" disabled={waiting} onClick={() => act("stand")}>Stand</button>
          {hand.player.length === 2 && (
            <button type="button" className="btn" disabled={waiting || balance < hand.stake} title={balance < hand.stake ? "Not enough credits to double" : undefined} onClick={() => act("double")}>Double</button>
          )}
        </div>
      ) : (
        <form className="slip" onSubmit={(event) => { event.preventDefault(); if (amount !== null && !waiting) void send("/api/gambling/blackjack", { stake: amount }, EMPTY, amount); }}>
          <StakeInput value={stake} onChange={setStake} balance={balance} disabled={waiting} />
          <button type="submit" className="btn btn-gold" disabled={waiting || amount === null}>{over ? "Deal again" : "Deal"}</button>
        </form>
      )}
      {error && <p className="red small hand-error" role="alert">{error}</p>}
      <p className="dim small bet-rules">Six decks, shuffled every hand. The dealer stands on 17 and blackjack pays 3 to 2, rounded down. No splitting or insurance.</p>
    </Card>
  );
}

/** `slots` counts the cards on the table; any without a card in `cards` are face down. */
function Row({ title, id, cards, slots, winner }: { title: string; id?: number; cards: string[]; slots: number; winner: boolean }) {
  return (
    <div className="card-row">
      <span className="label">{title}{cards.length > 0 && <b className="num"> {total(cards)}{slots > cards.length ? " + ?" : ""}</b>}</span>
      <div className={`playing-cards ${winner ? "winner" : ""}`}>
        {Array.from({ length: slots }, (_, index) => <PlayingCard key={`${id}-${index}`} card={cards[index]} />)}
        {!slots && <><span className="card-slot" /><span className="card-slot" /></>}
      </div>
    </div>
  );
}

function PlayingCard({ card }: { card?: string }) {
  const suit = card ? SUITS[card.slice(-1)] : undefined;
  const rank = card?.slice(0, -1);
  return (
    <span className={`playing-card ${card ? "face-up" : ""}`} role="img" aria-label={card ? `${rank} of ${suit?.name}` : "Face-down card"}>
      <span className="card-turn">
        <span className={`card-front ${card && "HD".includes(card.slice(-1)) ? "is-red" : ""}`}>{card && <><b>{rank}</b><span>{suit?.mark}</span></>}</span>
        <span className="card-back" />
      </span>
    </span>
  );
}
