import { useState } from "react";
import { ApiError } from "../api";
import { Card } from "../components/ui";
import { postJson } from "../premier/state";
import { StakeInput, validStake } from "./StakeInput";
import type { Hand } from "./types";

const SUITS: Record<string, { mark: string; name: string }> = {
  S: { mark: "♠", name: "spades" },
  H: { mark: "♥", name: "hearts" },
  D: { mark: "♦", name: "diamonds" },
  C: { mark: "♣", name: "clubs" },
};

function outcome(hand: Hand): { text: string; tone: string } {
  if (hand.result === "blackjack") return { text: `Blackjack! +${hand.payout - hand.stake}`, tone: "gold" };
  if (hand.result === "win") return { text: `${hand.dealer_total > 21 ? "Dealer busts. " : ""}You win +${hand.payout - hand.stake}`, tone: "green" };
  if (hand.result === "push") return { text: "Push: your stake is returned", tone: "muted" };
  return { text: `${hand.player_total > 21 ? "Bust. " : ""}You lose ${hand.stake}`, tone: "red" };
}

interface Reply {
  hand: Hand;
  credits: number;
}

export function Blackjack({ saved, csrf, balance, onCredits, reload }: { saved: Hand | null; csrf: string; balance: number; onCredits: (credits: number) => void; reload: () => void }) {
  const [hand, setHand] = useState<Hand | null>(saved);
  const [stake, setStake] = useState("10");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const playing = hand !== null && hand.result === null;
  const amount = validStake(stake, balance);

  const send = async (path: string, body: unknown) => {
    setBusy(true);
    setError(null);
    try {
      const reply = await postJson<Reply>(path, body, csrf);
      setHand(reply.hand);
      onCredits(reply.credits);
      if (reply.hand.result) reload(); // brings the leaderboard up to date
    } catch (failure) {
      setError(failure instanceof ApiError && failure.status === 409 ? `${failure.message} Reload the page to carry on.` : failure instanceof Error ? failure.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };
  const act = (action: "hit" | "stand" | "double") => hand && send(`/api/gambling/blackjack/${hand.id}`, { action, cards: hand.player.length });
  const end = hand?.result ? outcome(hand) : null;

  return (
    <Card label="Blackjack" className="blackjack">
      <div className="felt">
        <Row title="Dealer" cards={hand?.dealer ?? []} total={hand?.dealer_total} hidden={playing} />
        <div className="felt-middle" role="status">
          {end ? <b className={end.tone}>{end.text}</b> : <span className="muted">{playing ? `${hand.stake} credits on this hand` : "Place a stake to be dealt in"}</span>}
        </div>
        <Row title="You" cards={hand?.player ?? []} total={hand?.player_total} />
      </div>
      {playing ? (
        <div className="hand-actions">
          <button type="button" className="btn btn-gold" disabled={busy} onClick={() => act("hit")}>Hit</button>
          <button type="button" className="btn" disabled={busy} onClick={() => act("stand")}>Stand</button>
          {hand.player.length === 2 && (
            <button type="button" className="btn" disabled={busy || balance < hand.stake} title={balance < hand.stake ? "Not enough credits to double" : undefined} onClick={() => act("double")}>Double</button>
          )}
        </div>
      ) : (
        <form className="slip" onSubmit={(event) => { event.preventDefault(); if (amount !== null) void send("/api/gambling/blackjack", { stake: amount }); }}>
          <StakeInput value={stake} onChange={setStake} balance={balance} disabled={busy} />
          <button type="submit" className="btn btn-gold" disabled={busy || amount === null}>Deal</button>
        </form>
      )}
      {error && <p className="red small" role="alert">{error}</p>}
      <p className="dim small bet-rules">Six decks, shuffled every hand. The dealer stands on 17 and blackjack pays 3 to 2, rounded down. No splitting or insurance.</p>
    </Card>
  );
}

function Row({ title, cards, total, hidden = false }: { title: string; cards: string[]; total?: number; hidden?: boolean }) {
  return (
    <div className="card-row">
      <span className="label">{title}{cards.length > 0 && <b className="num"> {total}{hidden ? " + ?" : ""}</b>}</span>
      <div className="playing-cards">
        {cards.map((card, index) => {
          const suit = SUITS[card.slice(-1)];
          const rank = card.slice(0, -1);
          return (
            <span key={index} className={`playing-card ${"HD".includes(card.slice(-1)) ? "is-red" : ""}`} role="img" aria-label={`${rank} of ${suit?.name}`}>
              <b>{rank}</b><span>{suit?.mark}</span>
            </span>
          );
        })}
        {hidden && <span className="playing-card back" role="img" aria-label="Face-down card" />}
        {!cards.length && <><span className="playing-card slot" /><span className="playing-card slot" /></>}
      </div>
    </div>
  );
}
