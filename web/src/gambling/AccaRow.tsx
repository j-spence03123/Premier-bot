import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { timeAgo } from "../format";
import { postJson } from "../premier/state";
import { price } from "./BetSlip";
import type { Acca } from "./types";

const STATUS = { open: "Open", cashing: "Cashing out", won: "Won", lost: "Lost", void: "Refunded", cashed: "Cashed out" } as const;
const PICKS = {
  open: ["○", "To come"],
  won: ["✓", "Landed"],
  lost: ["✗", "Lost"],
  void: ["–", "Taken out"],
  off: ["○", "Not needed"],
} as const;

export function AccaRow({ acca, csrf, reload }: { acca: Acca; csrf: string; reload: () => void }) {
  const live = acca.status === "open" || acca.status === "cashing";
  const row = useRef<HTMLLIElement>(null);
  // Kept here because the cash out button is replaced when its value changes, which is one of the things that can go wrong.
  const [error, setError] = useState<string | null>(null);
  return (
    <li className="acca" ref={row} tabIndex={-1}>
      <div className="acca-head">
        <span className="bet-what">
          <b className="slip-name">{acca.name}</b>
          <span className="dim small">
            {acca.stake} at {price(acca.odds)} · {timeAgo(acca.placed_at)}
            {live && <> · returns {acca.returns.toLocaleString()}</>}
          </span>
        </span>
        <span className={`bet-status is-${acca.status}`}>
          {STATUS[acca.status]}
          {acca.payout > 0 && <b className="num"> +{acca.payout.toLocaleString()}</b>}
        </span>
      </div>
      <ul className="acca-picks">
        {acca.picks.map((pick) => (
          <li key={pick.id} className={`is-${pick.status}`}>
            <span className="pick-mark" aria-hidden="true">{PICKS[pick.status][0]}</span>
            <span>{pick.player.display_name}: {pick.label}</span>
            <span className="dim small num">{price(pick.odds)}</span>
            <span className="pick-status small">
              {pick.match_id ? <Link className="blue" to={`/matches/${pick.match_id}`}>{PICKS[pick.status][1]}</Link> : PICKS[pick.status][1]}
            </span>
          </li>
        ))}
      </ul>
      {acca.cashing && (
        <p className="muted small">
          <b className="num gold">{acca.cashing.value.toLocaleString()}</b> locked in, paid after {clock(acca.cashing.pays_at)}. If a pick's game had already started when you cashed out, that game counts instead.
        </p>
      )}
      {acca.cash_out !== null && <CashOut key={acca.cash_out} acca={acca} value={acca.cash_out} csrf={csrf} onError={setError} onDone={() => row.current?.focus({ preventScroll: true })} reload={reload} />}
      <div aria-live="polite">{error && acca.status === "open" && <p className="acca-error red small">{error}</p>}</div>
    </li>
  );
}

function clock(when: string): string {
  return new Date(when).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function CashOut({ acca, value, csrf, onError, onDone, reload }: { acca: Acca; value: number; csrf: string; onError: (error: string | null) => void; onDone: () => void; reload: () => void }) {
  const [sure, setSure] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const question = useRef<HTMLSpanElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const amount = value.toLocaleString();

  // Each step replaces the button that led to it, so the focus moves along with it.
  useEffect(() => {
    if (sure !== null) (sure ? question : button).current?.focus();
  }, [sure]);

  const confirm = async () => {
    setBusy(true);
    onError(null);
    try {
      await postJson(`/api/gambling/accas/${acca.id}/cashout`, { value }, csrf);
      onDone(); // still busy: the reload takes the buttons away
    } catch (failure) {
      onError(failure instanceof Error ? failure.message : "Couldn't cash out.");
      setSure(false);
      setBusy(false);
    }
    reload();
  };

  return (
    <div className="cash-out">
      {sure ? (
        <>
          <span className="small" ref={question} tabIndex={-1}>Take {amount} and give up the chance of {acca.returns.toLocaleString()}? You can't undo it. It's paid in about an hour, unless a pick's game has already started: then that game counts instead.</span>
          <button type="button" className="btn btn-gold" disabled={busy} onClick={() => void confirm()}>Yes, cash out {amount}</button>
          <button type="button" className="btn" disabled={busy} onClick={() => setSure(false)}>Keep it</button>
        </>
      ) : (
        <button type="button" className="btn btn-gold" ref={button} onClick={() => { onError(null); setSure(true); }}>Cash out {amount}</button>
      )}
    </div>
  );
}
