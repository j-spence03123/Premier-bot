import { type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../api";
import { Card } from "../components/ui";
import { postJson } from "../premier/state";
import { calmMotion } from "./effects";
import { StakeInput, validStake } from "./StakeInput";
import type { AccaQuote, BetPlayer, Market } from "./types";

export interface Pick {
  player: BetPlayer;
  market: Market;
}

export function price(odds: number): string {
  return (odds / 100).toFixed(2);
}

function returns(stake: number, odds: number): string {
  return ((BigInt(stake) * BigInt(odds)) / BigInt(100)).toLocaleString();
}

function wire({ player, market }: Pick) {
  return { player: player.member, market: market.key, line: market.line, odds: market.odds };
}

/** Everything picked so far: one pick is a single bet, more are an acca at combined odds. */
export function BetSlip({ picks, notice, busy, setBusy, onRemove, onClear, balance, csrf, reload }: { picks: Pick[]; notice: string | null; busy: boolean; setBusy: (busy: boolean) => void; onRemove: (pick: Pick) => void; onClear: () => void; balance: number; csrf: string; reload: () => void }) {
  const [stake, setStake] = useState("10");
  const [message, setMessage] = useState<{ text: string; bad: boolean } | null>(null);
  const { quote, error, retry } = useQuote(picks, csrf, reload);
  const column = useRef<HTMLDivElement>(null);
  const inView = useInView(column);
  const amount = validStake(stake, balance);
  const single = picks.length === 1 ? picks[0] : null;
  const odds = single ? single.market.odds : quote?.odds ?? null;
  const name = single ? "single" : quote?.name ?? "acca";
  const keys = picks.map((pick) => `${pick.player.member} ${pick.market.key} ${pick.market.line}`).join();

  // A message is about the picks it was shown for. "Bet placed" stays until the next pick.
  useEffect(() => setMessage((last) => (last && !last.bad && !keys ? last : null)), [keys]);

  // Its buttons go when they're used, so the focus moves to the slip and not back to the top of the page.
  const drop = (change: () => void) => {
    change();
    column.current?.focus({ preventScroll: true });
  };

  const place = async () => {
    if (amount === null || odds === null) return;
    setBusy(true);
    setMessage(null);
    try {
      if (single) await postJson("/api/gambling/bets", { ...wire(single), stake: amount }, csrf);
      else await postJson("/api/gambling/accas", { picks: picks.map(wire), odds, stake: amount }, csrf);
      setMessage({ text: `Bet placed: ${amount} on ${single ? `${single.player.display_name}, ${single.market.label}` : `${name.startsWith("8") ? "an" : "a"} ${name}`} at ${price(odds)}.`, bad: false });
      drop(onClear);
    } catch (failure) {
      const refused = failure instanceof ApiError && failure.status >= 400 && failure.status < 500;
      setMessage({ text: refused ? failure.message : "Something went wrong, so the bet may or may not be on. Check Your bets before trying again.", bad: true });
      retry();
    } finally {
      reload();
      setBusy(false);
    }
  };

  return (
    <div className="slip-column" ref={column} tabIndex={-1} role="group" aria-label="Bet slip">
      <Card label="Bet slip">
        {picks.length === 0 ? (
          <p className="muted small slip-empty">Pick a bet to start. Add more, on anyone, to combine them into an acca.</p>
        ) : (
          <form className="bet-slip" onSubmit={(event) => { event.preventDefault(); void place(); }}>
            <ul className="slip-picks">
              {picks.map((pick) => (
                <li key={`${pick.player.member}-${pick.market.key}`}>
                  <span className="bet-what">
                    <b>{pick.market.label}</b>
                    <span className="dim small">{pick.player.display_name}</span>
                  </span>
                  <span className="num">{price(pick.market.odds)}</span>
                  <button type="button" className="slip-remove" disabled={busy} aria-label={`Remove ${pick.player.display_name}, ${pick.market.label}`} onClick={() => drop(() => onRemove(pick))}>×</button>
                </li>
              ))}
            </ul>
            <div className="slip-total">
              <b className="slip-name">{name}</b>
              <span className="odds num" aria-live="polite">{odds === null ? "…" : price(odds)}</span>
            </div>
            {!single && quote && quote.tied.length > 0 && (
              <p className="dim small">Picks on the same player ({quote.tied.join(", ")}) pay less than multiplied, as one often brings the other.</p>
            )}
            {!single && quote?.same_game_odds && (
              <p className="dim small">If they all play in the same game it pays {price(quote.same_game_odds)}, as their results go together.</p>
            )}
            <StakeInput value={stake} onChange={setStake} balance={balance} disabled={busy} />
            <div className="slip-total">
              <span className="label">Returns</span>
              <b className="slip-returns num">{amount === null || odds === null ? "–" : returns(amount, odds)}</b>
            </div>
            <div className="slip-actions">
              <button type="submit" className="btn btn-gold" disabled={busy || amount === null || odds === null}>Place bet</button>
              {picks.length > 1 && <button type="button" className="btn" disabled={busy} onClick={() => drop(onClear)}>Clear</button>}
            </div>
          </form>
        )}
        <div className="slip-live small" aria-live="polite">
          {notice && <p className="gold">{notice}</p>}
          {message && <p className={`slip-message ${message.bad ? "red" : "green"}`}>{message.text}</p>}
          {error && !message?.bad && <p className="red">{error}</p>}
        </div>
        {error && <button type="button" className="btn slip-retry" onClick={retry}>Try again</button>}
      </Card>
      {picks.length > 0 && !inView && (
        <button type="button" className="slip-bar" onClick={() => column.current?.scrollIntoView({ behavior: calmMotion() ? "auto" : "smooth", block: "start" })}>
          <span><b>{picks.length}</b> {picks.length === 1 ? "pick" : "picks"}{odds !== null && <> at <b className="num">{price(odds)}</b></>}</span>
          <span>View slip</span>
        </button>
      )}
    </div>
  );
}

/** Whether enough of it is on screen to use, so the phone's shortcut to it can step aside. */
function useInView(target: RefObject<HTMLElement | null>): boolean {
  const [inView, setInView] = useState(true);
  useEffect(() => {
    if (!target.current || typeof IntersectionObserver !== "function") return;
    const observer = new IntersectionObserver((entries) => setInView(entries.some((entry) => entry.isIntersecting)), { rootMargin: "0px 0px -120px 0px" });
    observer.observe(target.current);
    return () => observer.disconnect();
  }, [target]);
  return inView;
}

/** The combined odds of two or more picks, from the server. Null while they're being worked out. */
function useQuote(picks: Pick[], csrf: string, reload: () => void): { quote: AccaQuote | null; error: string | null; retry: () => void } {
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((value) => value + 1), []);
  const wanted = picks.length > 1 ? JSON.stringify(picks.map(wire)) : "";
  const asked = `${attempt} ${wanted}`;
  const [found, setFound] = useState<{ asked: string; quote: AccaQuote | null; error: string | null }>({ asked: "", quote: null, error: null });
  useEffect(() => {
    if (!wanted) return;
    let stale = false;
    // A moment's wait, so sliding a kill line along doesn't ask about every one it passes.
    const timer = setTimeout(() => {
      postJson<AccaQuote>("/api/gambling/accas/quote", { picks: JSON.parse(wanted) }, csrf).then(
        (quote) => { if (!stale) setFound({ asked, quote, error: null }); },
        (failure: unknown) => {
          if (stale) return;
          setFound({ asked, quote: null, error: failure instanceof Error ? failure.message : "Couldn't work out the odds." });
          reload();
        },
      );
    }, 150);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [asked, wanted, csrf, reload]);
  return wanted && found.asked === asked ? { ...found, retry } : { quote: null, error: null, retry };
}
